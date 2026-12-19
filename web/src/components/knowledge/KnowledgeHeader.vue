<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { openPalette, setTheme, state } from '../../stores/app'
import { t } from '../../i18n'
import AccountMenu from '../AccountMenu.vue'
import Icon from '../Icon.vue'
import LanguageSelect from '../LanguageSelect.vue'
import PwaInstallButton from '../PwaInstallButton.vue'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  crumbs: { type: Array, default: () => [] },
  title: { type: String, default: '' },
  subline: { type: String, default: '' },
  mode: { type: String, default: 'read' },
  panelOpen: { type: Boolean, default: true },
  pinned: { type: Boolean, default: false },
  starred: { type: Boolean, default: false },
  isTemplate: { type: Boolean, default: false },
  settings: { type: Object, default: () => ({}) },
  user: { type: String, default: '' },
  canEdit: { type: Boolean, default: true },
  showEdit: { type: Boolean, default: true },
  showAi: { type: Boolean, default: true },
  aiBusy: { type: Boolean, default: false }
})

const emit = defineEmits([
  'toggle-panel',
  'go-home',
  'open-knowledge',
  'open-base',
  'open-doc',
  'share',
  'set-mode',
  'present',
  'search',
  'create',
  'ai',
  'pin',
  'star',
  'find',
  'move',
  'duplicate',
  'download',
  'translate',
  'print',
  'save-version',
  'back',
  'info',
  'mentions',
  'history',
  'comments',
  'delete',
  'update-settings',
  'template-toggle',
  'widget',
  'copy-markdown',
  'import'
])

const connectionLabel = computed(() => {
  if (state.connection === 'connected') return t('conn.live')
  if (state.connection === 'connecting') return t('conn.connecting')
  return t('conn.offline')
})

function toggleTheme() {
  setTheme(state.theme === 'dark' ? 'light' : 'dark')
}

const open = ref('')
const sub = ref('')
const subTop = ref(-6)
const subSide = ref('left')
const submenuRef = ref(null)
const root = ref(null)

const widths = [
  { id: 'default', label: '标准', icon: 'width-default' },
  { id: 'wide', label: '默认', icon: 'width-wide' },
  { id: 'full', label: '全宽', icon: 'width-full' }
]
const fontSizes = [
  { id: 'sm', label: '小' },
  { id: 'md', label: '标准' },
  { id: 'lg', label: '大' }
]
const toggles = [
  { id: 'allowComment', label: '允许评论' },
  { id: 'copySource', label: '复制时显示出处' },
  { id: 'showLikes', label: '显示点赞' },
  { id: 'watermark', label: '文档水印' }
]
const widgets = [
  { id: 'toc', label: '目录' },
  { id: 'info', label: '文档信息' },
  { id: 'wordCount', label: '字数统计' },
  { id: 'likes', label: '点赞' }
]
const downloads = [
  { id: 'markdown', label: 'Markdown (.md)' },
  { id: 'html', label: '网页 (.html)' },
  { id: 'word', label: 'Word (.doc)' },
  { id: 'text', label: '纯文本 (.txt)' },
  { id: 'pdf', label: 'PDF（打印）' }
]
const permissions = [
  { id: 'edit', label: '可编辑' },
  { id: 'read', label: '仅阅读' }
]
const linkAccess = [
  { id: 'team', label: '获得链接的人可阅读' },
  { id: 'private', label: '仅自己可见' }
]

const moreItems = computed(() => [
  { id: 'page-settings', label: '页面设置', icon: 'page-settings', children: true },
  { id: 'present', label: '演示模式', icon: 'presentation' },
  { id: 'find', label: '查找和替换', icon: 'find-replace' },
  { id: 'shortcut', label: '添加快捷方式到', icon: 'shortcut', children: true },
  { id: 'move', label: '移动到', icon: 'move' },
  { id: 'pin', label: props.pinned ? '取消“置顶”' : '添加到“置顶”', icon: 'pin' },
  { id: 'star', label: props.starred ? '取消收藏' : '添加到收藏', icon: 'star' },
  { id: 'template', label: '转换为模板', icon: 'convert-template', toggle: props.isTemplate },
  { id: 'duplicate', label: '创建副本', icon: 'copy' },
  { id: 'download', label: '下载为', icon: 'download', children: true },
  { id: 'translate', label: '翻译为英语', icon: 'translate' },
  { id: 'print', label: '打印', icon: 'print' },
  { id: 'save-version', label: '另存为版本', icon: 'save-version' },
  { id: 'permission', label: '文档权限', icon: 'doc-permission', children: true },
  { id: 'widget', label: '文档小组件', icon: 'doc-widget', children: true },
  { id: 'info', label: '文档信息', icon: 'info' },
  { id: 'mentions', label: '提及的人', icon: 'mention' },
  { id: 'history', label: '历史记录', icon: 'history' },
  { id: 'comments', label: '历史评论', icon: 'comments-history' },
  { id: 'more', label: '更多', icon: 'more', children: true },
  { id: 'delete', label: '删除', icon: 'trash', danger: true }
])

const moreGroups = computed(() => {
  const groups = []
  let current = []
  for (const item of moreItems.value) {
    if (['download', 'permission', 'widget', 'info', 'delete'].includes(item.id) && current.length) {
      groups.push(current)
      current = []
    }
    current.push(item)
  }
  if (current.length) groups.push(current)
  return groups
})

function toggle(name) {
  open.value = open.value === name ? '' : name
  sub.value = ''
  subTop.value = -6
  subSide.value = 'left'
}

function openSub(id, event = null) {
  if (!id) {
    sub.value = ''
    subTop.value = -6
    return
  }
  if (event?.type === 'mouseenter' && typeof window !== 'undefined' && window.innerWidth <= 720) return
  sub.value = id
  const item = event?.currentTarget?.closest?.('.kwh-item') || event?.target?.closest?.('.kwh-item')
  const menu = item?.closest?.('.kwh-menu')
  if (!item || !menu) {
    subTop.value = -6
    return
  }
  const itemRect = item.getBoundingClientRect()
  const menuRect = menu.getBoundingClientRect()
  const subWidth = 236
  const gap = 6
  const margin = 8
  const roomRight = window.innerWidth - menuRect.right
  const roomLeft = menuRect.left
  if (roomRight >= subWidth + gap + margin) subSide.value = 'right'
  else if (roomLeft >= subWidth + gap + margin) subSide.value = 'left'
  else subSide.value = roomRight >= roomLeft ? 'right' : 'left'
  let top = Math.max(-6, Math.round(itemRect.top - menuRect.top - 1))
  subTop.value = top
  nextTick(() => {
    const el = submenuRef.value
    if (!el) return
    const menuRect = menu.getBoundingClientRect()
    const subHeight = el.offsetHeight
    const viewportTop = menuRect.top + 1 + top
    const maxBottom = window.innerHeight - 8
    let delta = 0
    if (viewportTop + subHeight > maxBottom) delta -= viewportTop + subHeight - maxBottom
    if (viewportTop + delta < 8) delta += 8 - (viewportTop + delta)
    if (delta) {
      top = Math.max(-6, Math.round(top + delta))
      subTop.value = top
    }
  })
}

function act(id, event = null) {
  if (id === 'page-settings' || id === 'shortcut' || id === 'download' || id === 'permission' || id === 'widget' || id === 'more') {
    openSub(id, event)
    return
  }
  close()
  if (id === 'template') emit('template-toggle')
  else emit(id)
}

function close() {
  open.value = ''
  sub.value = ''
  subTop.value = -6
  subSide.value = 'left'
}

function onMoreScroll() {
  if (!sub.value) return
  sub.value = ''
  subTop.value = -6
  subSide.value = 'left'
}

function setSetting(key, value) {
  emit('update-settings', { [key]: value })
}

function settingOn(key) {
  return props.settings?.[key] !== false
}

function widgetOn(id) {
  return !!props.settings?.widgets?.[id]
}

function toggleWidget(id) {
  const widgets = { ...(props.settings?.widgets || {}) }
  if (widgets[id]) delete widgets[id]
  else widgets[id] = true
  emit('update-settings', { widgets })
}

function onOutside(event) {
  if (root.value && !root.value.contains(event.target)) close()
}

onMounted(() => document.addEventListener('pointerdown', onOutside, true))
onBeforeUnmount(() => document.removeEventListener('pointerdown', onOutside, true))
</script>

<template>
  <header ref="root" class="kwh">
    <button
      type="button"
      class="kwh-icon kwh-panel-toggle"
      :class="{ closed: !panelOpen }"
      :title="panelOpen ? '收起目录 (Ctrl+\\)' : '展开目录 (Ctrl+\\)'"
      :aria-label="panelOpen ? '收起目录' : '展开目录'"
      :aria-expanded="panelOpen"
      @click="emit('toggle-panel')"
    >
      <KbIcon :name="panelOpen ? 'sidebar-out' : 'sidebar-in'" :size="17" />
    </button>
    <div class="kwh-left">
      <div class="kwh-title-row">
        <button type="button" class="kwh-brand" :title="t('nav.workbench')" @click="emit('go-home')">
          <span class="kwh-brand-mark">H</span>
          <span class="kwh-brand-name">{{ t('app.title') }}</span>
        </button>
        <KbIcon name="chevron-right" :size="12" class="kwh-sep" />
        <nav class="kwh-crumbs">
          <template v-for="(crumb, index) in crumbs" :key="index">
            <KbIcon v-if="index" name="chevron-right" :size="12" class="kwh-sep" />
            <button v-if="crumb.action" type="button" class="kwh-crumb" @click="emit(crumb.action, crumb.payload)">{{ crumb.label }}</button>
            <span v-else class="kwh-crumb current">{{ crumb.label }}</span>
          </template>
          <button type="button" class="kwh-pin" :class="{ on: pinned }" :title="pinned ? '取消置顶' : '添加到置顶'" @click="emit('pin')">
            <KbIcon name="pin" :size="14" />
          </button>
        </nav>
      </div>
      <div class="kwh-sub">
        <span class="truncate">{{ subline }}</span>
        <span v-if="mode === 'edit'" class="kwh-mode">编辑中</span>
      </div>
    </div>

    <button type="button" class="kwh-command" :title="t('topbar.command')" @click="openPalette">
      <KbIcon name="search" :size="14" />
      <span>{{ t('topbar.command') }}</span>
      <kbd>⌘K</kbd>
    </button>

    <div class="kwh-right">
      <button type="button" class="btn primary sm kwh-share" @click="emit('share')"><KbIcon name="share" :size="14" /> <span class="kwh-btn-label">分享</span></button>

      <div v-if="showEdit" class="kwh-split">
        <button type="button" class="kwh-split-main" @click="emit('set-mode', mode === 'edit' ? 'read' : 'edit')">
          <KbIcon :name="mode === 'edit' ? 'eye' : 'edit'" :size="14" />
          <span>{{ mode === 'edit' ? '完成' : '编辑' }}</span>
        </button>
        <button type="button" class="kwh-split-caret" :class="{ active: open === 'edit' }" @click="toggle('edit')"><KbIcon name="chevron-down" :size="12" /></button>
        <div v-if="open === 'edit'" class="kwh-menu kwh-menu-right">
          <button type="button" class="kwh-item" :class="{ on: mode === 'edit' }" @click="close(); emit('set-mode', 'edit')"><KbIcon name="edit" :size="16" /> 编辑</button>
          <button type="button" class="kwh-item" :class="{ on: mode === 'read' }" @click="close(); emit('set-mode', 'read')"><KbIcon name="eye" :size="16" /> 阅读</button>
          <div class="kwh-sep-line"></div>
          <button type="button" class="kwh-item" @click="close(); emit('present')"><KbIcon name="presentation" :size="16" /> 演示模式</button>
        </div>
      </div>

      <button v-if="showEdit" type="button" class="kwh-icon kwh-hide-sm" :class="{ on: starred }" :title="starred ? '取消收藏' : '添加到收藏'" @click="emit('star')"><KbIcon name="star" :size="17" /></button>

      <div class="kwh-anchor">
        <button type="button" class="kwh-icon" :class="{ active: open === 'more' }" title="更多" @click="toggle('more')"><KbIcon name="more" :size="17" /></button>
        <div v-if="open === 'more'" class="kwh-menu kwh-menu-right kwh-more">
          <div class="kwh-more-list" @scroll="onMoreScroll">
          <div v-for="(group, gi) in moreGroups" :key="gi" class="kwh-group">
            <button
              v-for="item in group"
              :key="item.id"
              type="button"
              class="kwh-item"
              :class="{ danger: item.danger, on: item.toggle, hover: sub === item.id }"
              @mouseenter="item.children ? openSub(item.id, $event) : openSub('')"
              @click="act(item.id, $event)"
            >
              <KbIcon :name="item.icon" :size="16" />
              <span>{{ item.label }}</span>
              <span v-if="item.toggle !== undefined" class="kwh-switch" :class="{ on: item.toggle }"><i></i></span>
              <KbIcon v-else-if="item.children" name="chevron-right" :size="13" class="kwh-arrow" />
            </button>
          </div>
          </div>

          <div v-if="sub === 'page-settings'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">为当前窗口选择合适页宽</div>
            <div class="kwh-widths">
              <button
                v-for="item in widths"
                :key="item.id"
                type="button"
                class="kwh-width"
                :class="{ on: (settings.width || 'wide') === item.id }"
                @click="setSetting('width', item.id)"
              >
                <span class="kwh-width-page"><i :class="item.id"></i></span>
                <span>{{ item.label }}</span>
              </button>
            </div>
            <div class="kwh-sep-line"></div>
            <div class="kwh-sub-title">字体大小</div>
            <div class="kwh-seg">
              <button
                v-for="item in fontSizes"
                :key="item.id"
                type="button"
                :class="{ on: (settings.fontSize || 'md') === item.id }"
                @click="setSetting('fontSize', item.id)"
              >{{ item.label }}</button>
            </div>
            <div class="kwh-sep-line"></div>
            <button v-for="item in toggles" :key="item.id" type="button" class="kwh-item" @click="setSetting(item.id, !settingOn(item.id))">
              <KbIcon :name="item.id === 'watermark' ? 'watermark' : item.id === 'copySource' ? 'copy-source' : item.id === 'showLikes' ? 'like' : 'comment'" :size="16" />
              <span>{{ item.label }}</span>
              <span class="kwh-switch" :class="{ on: settingOn(item.id) }"><i></i></span>
            </button>
          </div>

          <div v-else-if="sub === 'shortcut'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">添加快捷方式到</div>
            <button type="button" class="kwh-item" @click="close(); emit('widget', 'shortcut')"><KbIcon name="sidebar" :size="16" /> 左侧目录</button>
            <button type="button" class="kwh-item" @click="close(); emit('pin')"><KbIcon name="pin" :size="16" /> 置顶文档</button>
            <button type="button" class="kwh-item" @click="close(); emit('star')"><KbIcon name="star" :size="16" /> {{ starred ? '取消收藏' : '收藏文档' }}</button>
          </div>

          <div v-else-if="sub === 'download'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">下载为</div>
            <button v-for="item in downloads" :key="item.id" type="button" class="kwh-item" @click="close(); emit('download', item.id)">
              <KbIcon name="download" :size="16" />
              <span>{{ item.label }}</span>
            </button>
          </div>

          <div v-else-if="sub === 'permission'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">谁可以编辑</div>
            <button v-for="item in permissions" :key="item.id" type="button" class="kwh-item" @click="setSetting('permission', item.id)">
              <KbIcon :name="item.id === 'edit' ? 'edit' : 'eye'" :size="16" />
              <span>{{ item.label }}</span>
              <KbIcon v-if="(settings.permission || 'edit') === item.id" name="check" :size="14" class="kwh-check" />
            </button>
            <div class="kwh-sep-line"></div>
            <div class="kwh-sub-title">链接权限</div>
            <button v-for="item in linkAccess" :key="item.id" type="button" class="kwh-item" @click="setSetting('linkAccess', item.id)">
              <KbIcon :name="item.id === 'team' ? 'users' : 'lock'" :size="16" />
              <span>{{ item.label }}</span>
              <KbIcon v-if="(settings.linkAccess || 'team') === item.id" name="check" :size="14" class="kwh-check" />
            </button>
          </div>

          <div v-else-if="sub === 'widget'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">文档小组件</div>
            <button v-for="item in widgets" :key="item.id" type="button" class="kwh-item" @click="toggleWidget(item.id)">
              <KbIcon :name="item.id === 'toc' ? 'toc' : item.id === 'info' ? 'info' : item.id === 'wordCount' ? 'word-count' : 'like'" :size="16" />
              <span>{{ item.label }}</span>
              <span class="kwh-switch" :class="{ on: widgetOn(item.id) }"><i></i></span>
            </button>
          </div>

          <div v-else-if="sub === 'more'" ref="submenuRef" class="kwh-submenu" :class="{ 'side-right': subSide === 'right' }" :style="{ top: `${subTop}px` }">
            <div class="kwh-sub-title">更多</div>
            <button type="button" class="kwh-item" @click="close(); emit('copy-markdown')"><KbIcon name="copy" :size="16" /> 复制全文 Markdown</button>
            <button type="button" class="kwh-item" @click="close(); emit('import')"><KbIcon name="upload" :size="16" /> 导入 Markdown 文件</button>
            <button type="button" class="kwh-item" @click="close(); emit('find')"><KbIcon name="search" :size="16" /> 查找和替换</button>
          </div>
        </div>
      </div>

      <span class="kwh-divider"></span>
      <button type="button" class="kwh-icon kwh-hide-sm" title="搜索" @click="emit('search')"><KbIcon name="search" :size="17" /></button>

      <div class="kwh-anchor kwh-hide-sm">
        <button type="button" class="kwh-icon" :class="{ active: open === 'create' }" title="新建" @click="toggle('create')"><KbIcon name="plus" :size="17" /></button>
        <div v-if="open === 'create'" class="kwh-menu kwh-menu-right kwh-create">
          <button type="button" class="kwh-item" @click="close(); emit('create', 'doc')"><KbIcon name="doc" :size="16" /> 文档</button>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'table')"><KbIcon name="table" :size="16" /> 表格</button>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'bitable')"><KbIcon name="board" :size="16" /> 多维表格</button>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'flow')"><KbIcon name="flow" :size="16" /> 流程图</button>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'mindmap')"><KbIcon name="mindmap" :size="16" /> 思维导图</button>
          <div class="kwh-sep-line"></div>
          <div class="kwh-sub-title">文档应用</div>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'template')"><KbIcon name="template" :size="16" /> 模板库</button>
          <div class="kwh-sep-line"></div>
          <div class="kwh-sub-title">上传及导入</div>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'import')"><KbIcon name="upload" :size="16" /> 导入文件为文档</button>
          <button type="button" class="kwh-item" @click="close(); emit('create', 'image')"><KbIcon name="image" :size="16" /> 上传图片到当前文档</button>
        </div>
      </div>

      <span class="kwh-divider"></span>
      <button v-if="showAi" type="button" class="kwh-ai" :class="{ busy: aiBusy }" @click="emit('ai')">
        <span class="kwh-ai-dot"><KbIcon name="ai" :size="13" /></span>
        <span class="kwh-ai-text">问问 豪源</span>
      </button>

      <span class="kwh-divider"></span>
      <span class="kwh-pwa"><PwaInstallButton /></span>
      <span class="conn-pill kwh-conn">
        <span class="status-dot" :class="state.connection === 'connected' ? 'done' : state.connection === 'connecting' ? 'running' : 'error'" />
        <span class="kwh-conn-text">{{ connectionLabel }}</span>
      </span>
      <button type="button" class="icon-btn kwh-theme" :title="state.theme === 'dark' ? t('nav.switchLight') : t('nav.switchDark')" @click="toggleTheme">
        <Icon :name="state.theme === 'dark' ? 'sun' : 'moon'" :size="16" />
      </button>
      <LanguageSelect />
      <AccountMenu v-if="state.auth.authenticated" />
      <button type="button" class="kwh-icon kwh-back" title="回退上一个页面" aria-label="回退上一个页面" @click="emit('back')">
        <KbIcon name="arrow-left" :size="17" />
      </button>
    </div>
  </header>
</template>

<style scoped>
.kwh {
  position: relative;
  z-index: 40;
  flex: 0 0 var(--topbar-h);
  height: var(--topbar-h);
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface) 55%, transparent);
  backdrop-filter: blur(14px) saturate(140%);
  color: var(--ink);
}
.kwh::after {
  content: "";
  position: absolute;
  left: 0; right: 0; bottom: -1px;
  height: 1px;
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--brand) 26%, transparent), transparent);
  pointer-events: none;
}
.kwh-left { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 1px; }
.kwh-title-row { display: flex; align-items: center; gap: 5px; min-width: 0; }
.kwh-brand {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
  min-width: 0;
  margin-left: -4px;
  padding: 2px 6px 2px 4px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font-family: inherit;
  cursor: pointer;
  transition: background .14s;
}
.kwh-brand:hover { background: var(--surface-2); }
.kwh-brand:active { transform: translateY(1px); }
.kwh-brand-mark {
  width: 22px; height: 22px; flex: 0 0 22px;
  display: grid; place-items: center;
  border-radius: 7px;
  background: linear-gradient(140deg, var(--brand), var(--brand-2));
  color: #fff;
  font-size: 10px;
  font-weight: 800;
  box-shadow: 0 4px 12px color-mix(in srgb, var(--brand) 28%, transparent);
}
.kwh-brand-name { font-size: 12px; font-weight: 650; color: var(--muted); letter-spacing: .01em; }
.kwh-crumbs { display: flex; align-items: center; gap: 4px; min-width: 0; font-size: 12.5px; }
.kwh-crumb {
  border: none;
  background: transparent;
  color: var(--muted);
  font-size: 12.5px;
  padding: 2px 5px;
  border-radius: 6px;
  cursor: pointer;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kwh-crumb:hover { background: var(--surface-2); color: var(--ink); }
.kwh-crumb.current { color: var(--ink); font-weight: 620; max-width: 280px; cursor: default; }
.kwh-sep { color: var(--faint); flex-shrink: 0; }
.kwh-pin { width: 24px; height: 24px; display: grid; place-items: center; border: none; border-radius: 6px; background: transparent; color: var(--faint); cursor: pointer; flex-shrink: 0; }
.kwh-pin:hover { background: var(--surface-2); color: var(--ink); }
.kwh-pin.on { color: var(--brand); }
.kwh-sub { display: flex; align-items: center; gap: 8px; padding-left: 30px; font-size: 10.5px; color: var(--faint); min-height: 15px; white-space: nowrap; overflow: hidden; }
.kwh-mode { padding: 0 6px; border-radius: 99px; background: var(--brand-soft); color: var(--brand); font-size: 10px; }
.kwh-command {
  flex: 0 1 230px;
  min-width: 0;
  height: 34px;
  margin-left: 6px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-2) 72%, transparent);
  color: var(--faint);
  font-size: 11.5px;
  transition: all .16s var(--ease);
}
.kwh-command:hover { border-color: var(--brand-line); color: var(--ink-2); background: var(--surface-2); }
.kwh-command span { flex: 1; min-width: 0; text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwh-command kbd {
  font-family: var(--font-mono);
  font-size: 9px;
  padding: 1px 5px;
  border-radius: 5px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--faint);
}

.kwh-right { display: flex; align-items: center; gap: 5px; flex-shrink: 0; min-width: 0; }
.kwh-icon { width: 32px; height: 32px; display: grid; place-items: center; border: none; border-radius: 9px; background: transparent; color: var(--muted); cursor: pointer; transition: background .14s, color .14s; }
.kwh-icon:hover,
.kwh-icon.active { background: var(--surface-2); color: var(--ink); }
.kwh-icon.on { color: var(--brand); }
.kwh-panel-toggle { flex: 0 0 32px; }
.kwh-panel-toggle.closed { background: var(--brand-soft); color: var(--brand); }
.kwh-panel-toggle.closed:hover { background: var(--surface-2); color: var(--brand); }
.kwh-share { height: 30px; padding: 0 12px; border-radius: 9px; font-size: 12.5px; }
.kwh-split { position: relative; display: inline-flex; align-items: center; height: 32px; margin-left: 1px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface-2); }
.kwh-split-main { display: inline-flex; align-items: center; gap: 6px; height: 100%; padding: 0 10px; border: none; background: transparent; color: var(--ink-2); font-size: 12.5px; cursor: pointer; border-radius: 9px 0 0 9px; }
.kwh-split-main:hover { background: var(--surface-3); color: var(--ink); }
.kwh-split-caret { display: grid; place-items: center; width: 26px; height: 100%; border: none; border-left: 1px solid var(--line); background: transparent; color: var(--muted); cursor: pointer; border-radius: 0 9px 9px 0; }
.kwh-split-caret:hover,
.kwh-split-caret.active { background: var(--surface-3); color: var(--ink); }
.kwh-divider { width: 1px; height: 18px; margin: 0 3px; background: var(--line); }
.kwh-anchor { position: relative; }
.kwh-pwa { display: inline-flex; }
.kwh-conn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  padding: 0 9px;
  border-radius: 99px;
  border: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-2) 65%, transparent);
  color: var(--muted);
  font-size: 10.5px;
  font-weight: 560;
  white-space: nowrap;
}
.kwh-theme { width: 30px; height: 30px; }
.kwh-ai {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px 0 7px;
  border: 1px solid color-mix(in srgb, var(--brand) 28%, transparent);
  border-radius: 99px;
  background: linear-gradient(135deg, color-mix(in srgb, var(--brand) 10%, transparent), color-mix(in srgb, var(--brand-2) 8%, transparent));
  color: var(--brand);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: transform .12s, box-shadow .14s;
}
[data-theme="dark"] .kwh-ai { color: #c7b8ff; }
.kwh-ai:hover { box-shadow: 0 2px 10px color-mix(in srgb, var(--brand) 22%, transparent); transform: translateY(-1px); }
.kwh-ai.busy { opacity: .7; }
.kwh-ai-dot { width: 20px; height: 20px; display: grid; place-items: center; border-radius: 50%; background: linear-gradient(135deg, #7b61ff, #b06cff); color: #fff; }
.kwh-avatar { width: 30px; height: 30px; margin-left: 3px; display: grid; place-items: center; border-radius: 50%; background: linear-gradient(135deg, var(--brand), var(--brand-2)); color: #fff; font-size: 12px; font-weight: 700; }

.kwh-menu {
  position: absolute;
  top: calc(100% + 6px);
  z-index: 60;
  min-width: 200px;
  padding: 6px;
  border: 1px solid var(--kb-line);
  border-radius: 11px;
  background: var(--kb-bg);
  box-shadow: var(--kb-shadow-lg);
  animation: kwh-pop .12s ease-out;
}
@keyframes kwh-pop {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: none; }
}
.kwh-menu-right { right: 0; }
.kwh-more {
  width: 232px;
  display: flex;
  flex-direction: column;
  max-height: calc(100vh - var(--topbar-h, 48px) - 18px);
  max-height: calc(100dvh - var(--topbar-h, 48px) - 18px);
}
.kwh-more-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: thin;
  touch-action: pan-y;
}
.kwh-create { width: 220px; }
.kwh-group + .kwh-group { margin-top: 4px; padding-top: 4px; border-top: 1px solid var(--kb-line-soft); }
.kwh-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--kb-ink);
  font-size: 13.5px;
  text-align: left;
  cursor: pointer;
}
.kwh-item span:first-of-type { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kwh-item:hover,
.kwh-item.hover { background: var(--kb-hover); }
.kwh-item.on { color: var(--kb-blue); }
.kwh-item.danger { color: #f53f3f; }
.kwh-item.danger:hover { background: rgba(245, 63, 63, .1); }
.kwh-arrow { color: var(--kb-faint); }
.kwh-check { color: var(--kb-blue); }
.kwh-sep-line { height: 1px; margin: 5px 4px; background: var(--kb-line-soft); }
.kwh-switch { position: relative; flex: 0 0 30px; width: 30px; height: 18px; border-radius: 99px; background: var(--kb-line); transition: background .16s; }
.kwh-switch i { position: absolute; top: 2px; left: 2px; width: 14px; height: 14px; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0, 0, 0, .2); transition: transform .16s; }
.kwh-switch.on { background: var(--kb-blue); }
.kwh-switch.on i { transform: translateX(12px); }
.kwh-submenu {
  position: absolute;
  right: calc(100% + 6px);
  top: -6px;
  width: 236px;
  padding: 6px;
  border: 1px solid var(--kb-line);
  border-radius: 11px;
  background: var(--kb-bg);
  box-shadow: var(--kb-shadow-lg);
  animation: kwh-pop .12s ease-out;
}
.kwh-submenu.side-right {
  right: auto;
  left: calc(100% + 6px);
}
.kwh-sub-title { padding: 5px 10px 4px; font-size: 12px; color: var(--kb-faint); }
.kwh-widths { display: flex; gap: 6px; padding: 4px 8px 8px; }
.kwh-width { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 5px; padding: 6px 4px; border: 1px solid transparent; border-radius: 8px; background: transparent; color: var(--kb-muted); font-size: 12px; cursor: pointer; }
.kwh-width:hover { background: var(--kb-hover); }
.kwh-width.on { border-color: var(--kb-blue); background: var(--kb-blue-soft); color: var(--kb-blue); }
.kwh-width-page { width: 46px; height: 36px; display: grid; place-items: center; border-radius: 5px; background: var(--kb-bg-2); border: 1px solid var(--kb-line-soft); }
.kwh-width-page i { display: block; height: 22px; border-radius: 2px; background: var(--kb-faint); opacity: .55; }
.kwh-width-page i.default { width: 16px; }
.kwh-width-page i.wide { width: 26px; }
.kwh-width-page i.full { width: 36px; }
.kwh-seg { display: flex; gap: 4px; padding: 2px 8px 8px; }
.kwh-seg button { flex: 1; height: 30px; border: 1px solid var(--kb-line); border-radius: 7px; background: var(--kb-bg); color: var(--kb-ink-2); font-size: 13px; cursor: pointer; }
.kwh-seg button.on { border-color: var(--kb-blue); background: var(--kb-blue-soft); color: var(--kb-blue); font-weight: 600; }

@media (max-width: 1600px) {
  .kwh-command { display: none; }
  .kwh-conn-text { display: none; }
  .kwh-conn { padding: 0 7px; }
  .kwh-pwa { display: none; }
  .kwh :deep(.lang-label),
  .kwh :deep(.lang-caret) { display: none; }
  .kwh :deep(.lang-button) { width: 32px; justify-content: center; padding: 0; }
}
@media (max-width: 1180px) {
  .kwh-ai-text { display: none; }
  .kwh-ai { padding: 0 6px; }
  .kwh-crumb.current { max-width: 220px; }
}
@media (max-width: 980px) {
  .kwh-ai-text { display: none; }
  .kwh-ai { padding: 0 6px; }
  .kwh-crumb { max-width: 110px; }
  .kwh-crumb.current { max-width: 170px; }
  .kwh-brand-name,
  .kwh-sub,
  .kwh-pin,
  .kwh-divider { display: none; }
}
@media (max-width: 720px) {
  .kwh { padding: 0 8px; gap: 6px; }
  .kwh-left { flex-direction: row; align-items: center; gap: 4px; }
  .kwh-crumbs { flex: 1; min-width: 0; }
  .kwh-crumbs .kwh-crumb:not(.current),
  .kwh-crumbs .kwh-sep { display: none; }
  .kwh-crumb.current { max-width: none; flex: 1; min-width: 0; font-size: 14px; }
  .kwh-sub,
  .kwh-hide-sm,
  .kwh-split-caret,
  .kwh-pin,
  .kwh-avatar,
  .kwh-conn,
  .kwh-theme,
  .kwh-pwa,
  .kwh-divider,
  .kwh-command { display: none; }
  .kwh-btn-label { display: none; }
  .kwh-share { padding: 0 9px; }
  .kwh-split-main span { display: none; }
  .kwh-split-main { padding: 0 9px; }
  .kwh-right { gap: 2px; }
  .kwh-submenu,
  .kwh-submenu.side-right { right: auto !important; left: 0 !important; }
  .kwh-more { width: 216px; }
}
</style>
