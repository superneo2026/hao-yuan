<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { t } from '../i18n'
import Icon from '../components/Icon.vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
  selected: { type: String, default: '' },
  dirtyPaths: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false }
})
const emit = defineEmits(['open', 'create', 'rename', 'delete', 'refresh'])

const expanded = ref(new Set())
const query = ref('')
const selectedPath = ref(props.selected)
const menu = reactive({ open: false, x: 0, y: 0, item: null })

const dirtySet = computed(() => new Set(props.dirtyPaths || []))

function nameOf(item) {
  return item.name || String(item.path).split('/').pop()
}

const childrenMap = computed(() => {
  const present = new Set(props.items.map((item) => item.path))
  const map = new Map()
  map.set('', [])
  for (const item of props.items) {
    const parts = String(item.path).split('/')
    const parent = parts.length > 1 ? parts.slice(0, -1).join('/') : ''
    const key = parent && present.has(parent) ? parent : ''
    if (!map.has(key)) map.set(key, [])
    map.get(key).push(item)
  }
  for (const list of map.values()) {
    list.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'dir' ? -1 : 1
      return nameOf(a).localeCompare(nameOf(b))
    })
  }
  return map
})

function parentsOf(path) {
  const parts = String(path || '').split('/')
  const out = []
  for (let i = 1; i < parts.length; i += 1) out.push(parts.slice(0, i).join('/'))
  return out
}

watch(
  () => props.selected,
  (path) => {
    selectedPath.value = path
    if (!path) return
    const next = new Set(expanded.value)
    for (const parent of parentsOf(path)) next.add(parent)
    expanded.value = next
  },
  { immediate: true }
)

const rows = computed(() => {
  const search = query.value.trim().toLowerCase()
  if (search) {
    return props.items
      .filter((item) => String(item.path).toLowerCase().includes(search))
      .slice(0, 500)
      .sort((a, b) => String(a.path).localeCompare(String(b.path)))
      .map((item) => ({
        ...item,
        name: nameOf(item),
        depth: parentsOf(item.path).length
      }))
  }
  const out = []
  const walk = (parent, depth) => {
    for (const item of childrenMap.value.get(parent) || []) {
      if (out.length >= 1600) return
      out.push({ ...item, name: nameOf(item), depth })
      if (item.type === 'dir' && expanded.value.has(item.path)) {
        walk(item.path, depth + 1)
      }
    }
  }
  walk('', 0)
  return out
})

function toggle(row) {
  selectedPath.value = row.path
  if (row.type !== 'dir') {
    emit('open', row.path)
    return
  }
  const next = new Set(expanded.value)
  if (next.has(row.path)) next.delete(row.path)
  else next.add(row.path)
  expanded.value = next
}

function targetParent(item = menu.item) {
  if (item) {
    if (item.type === 'dir') return item.path
    const parts = String(item.path).split('/')
    parts.pop()
    return parts.join('/')
  }
  if (selectedPath.value) {
    const known = props.items.find((entry) => entry.path === selectedPath.value)
    if (known?.type === 'dir') return selectedPath.value
    if (known?.type === 'file') {
      const parts = selectedPath.value.split('/')
      parts.pop()
      return parts.join('/')
    }
  }
  return ''
}

function createInSelected(kind) {
  emit('create', { kind, parent: targetParent(null) })
}

function openMenu(event, item) {
  const width = 190
  const height = 210
  menu.open = true
  menu.item = item
  menu.x = Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8))
  menu.y = Math.max(8, Math.min(event.clientY, window.innerHeight - height - 8))
}

function closeMenu() {
  menu.open = false
}

function action(kind) {
  const item = menu.item
  closeMenu()
  if (kind === 'open' && item) emit('open', item.path)
  else if (kind === 'newFile') emit('create', { kind: 'file', parent: targetParent(item) })
  else if (kind === 'newFolder') emit('create', { kind: 'dir', parent: targetParent(item) })
  else if (kind === 'rename' && item) emit('rename', item.path)
  else if (kind === 'delete' && item) emit('delete', { path: item.path, type: item.type })
  else if (kind === 'refresh') emit('refresh')
}

function fileColor(name) {
  if (/\.(vue|jsx|tsx)$/.test(name)) return 'var(--good)'
  if (/\.(js|ts|mjs|cjs)$/.test(name)) return 'var(--warn)'
  if (/\.(py|go|rs|java|c|cpp|h)$/.test(name)) return 'var(--brand-2)'
  if (/\.(json|ya?ml|toml|ini)$/.test(name)) return 'var(--muted)'
  if (/\.(md|txt)$/.test(name)) return 'var(--faint)'
  if (/\.(css|scss|less)$/.test(name)) return 'var(--brand)'
  return 'var(--muted)'
}

function onGlobalDown(event) {
  if (!menu.open) return
  if (event.target instanceof Element && event.target.closest('.explorer-menu')) return
  closeMenu()
}

function onGlobalKey(event) {
  if (event.key === 'Escape') closeMenu()
}

onMounted(() => {
  window.addEventListener('mousedown', onGlobalDown)
  window.addEventListener('keydown', onGlobalKey)
  window.addEventListener('scroll', closeMenu, true)
  window.addEventListener('resize', closeMenu)
})
onBeforeUnmount(() => {
  window.removeEventListener('mousedown', onGlobalDown)
  window.removeEventListener('keydown', onGlobalKey)
  window.removeEventListener('scroll', closeMenu, true)
  window.removeEventListener('resize', closeMenu)
})
</script>

<template>
  <div class="explorer">
    <div class="explorer-head">
      <span class="explorer-title">{{ t('ide.explorer') }}</span>
      <div class="explorer-actions">
        <button type="button" class="explorer-btn" :title="t('ide.newFile')" @click="createInSelected('file')">
          <Icon name="file" :size="14" />
        </button>
        <button type="button" class="explorer-btn" :title="t('ide.newFolder')" @click="createInSelected('dir')">
          <Icon name="folder" :size="14" />
        </button>
        <button type="button" class="explorer-btn" :title="t('ide.refresh')" @click="emit('refresh')">
          <Icon name="refresh" :size="14" />
        </button>
      </div>
    </div>

    <div class="explorer-search-wrap">
      <Icon name="search" :size="13" class="explorer-search-icon" />
      <input v-model="query" class="explorer-search" :placeholder="t('ide.filter')" />
    </div>

    <div class="explorer-scroll" @contextmenu.self.prevent="openMenu($event, null)">
      <button
        v-for="row in rows"
        :key="row.path"
        type="button"
        class="explorer-row"
        :class="{ selected: row.path === selectedPath, dir: row.type === 'dir' }"
        :style="{ paddingLeft: `${8 + Math.min(row.depth, 12) * 13}px` }"
        :title="row.path"
        @click="toggle(row)"
        @contextmenu.prevent.stop="openMenu($event, row)"
      >
        <span class="explorer-caret">
          <Icon
            v-if="row.type === 'dir'"
            :name="expanded.has(row.path) ? 'chevron-down' : 'chevron-right'"
            :size="11"
          />
        </span>
        <Icon
          :name="row.type === 'dir' ? 'folder' : 'file'"
          :size="14"
          :style="{ color: row.type === 'dir' ? 'var(--warn)' : fileColor(row.name) }"
        />
        <span class="truncate explorer-name">{{ row.name }}</span>
        <span v-if="dirtySet.has(row.path)" class="explorer-dirty" :title="t('ide.unsaved')" />
      </button>
      <div v-if="!rows.length" class="explorer-empty">
        {{ loading ? t('ide.loading') : query ? t('ide.noMatch') : t('ide.empty') }}
      </div>
    </div>

    <Teleport to="body">
      <div
        v-if="menu.open"
        class="explorer-menu"
        :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
        @mousedown.stop
        @contextmenu.prevent
      >
        <button v-if="menu.item && menu.item.type === 'file'" type="button" @click="action('open')">
          {{ t('ide.open') }}
        </button>
        <button type="button" @click="action('newFile')">{{ t('ide.newFile') }}</button>
        <button type="button" @click="action('newFolder')">{{ t('ide.newFolder') }}</button>
        <div v-if="menu.item" class="menu-sep" />
        <button v-if="menu.item" type="button" @click="action('rename')">{{ t('ide.rename') }}</button>
        <button v-if="menu.item" type="button" class="danger" @click="action('delete')">{{ t('ide.delete') }}</button>
        <div class="menu-sep" />
        <button type="button" @click="action('refresh')">{{ t('ide.refresh') }}</button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.explorer { display: flex; flex-direction: column; height: 100%; min-height: 0; background: var(--surface); }
.explorer-head {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  gap: 6px;
  height: 38px;
  padding: 0 8px 0 12px;
  border-bottom: 1px solid var(--line);
  background: color-mix(in srgb, var(--surface-2) 70%, transparent);
}
.explorer-title { flex: 1; font-size: 10px; font-weight: 700; letter-spacing: .12em; color: var(--faint); text-transform: uppercase; }
.explorer-actions { display: flex; align-items: center; gap: 2px; }
.explorer-btn {
  display: inline-grid; place-items: center; width: 26px; height: 26px; padding: 0;
  border: 1px solid transparent; border-radius: 7px; background: transparent; color: var(--muted);
  transition: color .14s var(--ease), background .14s var(--ease), border-color .14s var(--ease);
}
.explorer-btn:hover { color: var(--ink); background: var(--surface-3); border-color: var(--line); }
.explorer-search-wrap { position: relative; flex: 0 0 auto; padding: 7px 8px; border-bottom: 1px solid var(--line); }
.explorer-search-icon { position: absolute; left: 16px; top: 50%; transform: translateY(-50%); color: var(--faint); pointer-events: none; }
.explorer-search {
  width: 100%; height: 30px; padding: 0 9px 0 28px; border-radius: 8px;
  border: 1px solid var(--line); background: var(--surface-2); color: var(--ink);
  font-size: 12px; outline: none; transition: border-color .14s var(--ease), background .14s var(--ease);
}
.explorer-search:focus { border-color: var(--brand-line); background: var(--surface); }
.explorer-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 5px 4px 12px; }
.explorer-row {
  width: 100%; display: flex; align-items: center; gap: 6px; height: 27px;
  padding-right: 8px; border: 0; border-radius: 6px; background: transparent;
  color: var(--ink-2); font: inherit; font-size: 12px; text-align: left; cursor: pointer;
}
.explorer-row:hover { background: var(--surface-2); }
.explorer-row.selected { background: var(--brand-soft); color: var(--ink); }
.explorer-caret { width: 12px; height: 12px; flex: 0 0 12px; display: grid; place-items: center; color: var(--faint); }
.explorer-name { min-width: 0; flex: 1; }
.explorer-row.dir .explorer-name { color: var(--ink); font-weight: 520; }
.explorer-dirty { width: 6px; height: 6px; flex: 0 0 6px; border-radius: 50%; background: var(--warn); box-shadow: 0 0 0 2px color-mix(in srgb, var(--warn) 18%, transparent); }
.explorer-empty { padding: 26px 12px; text-align: center; color: var(--faint); font-size: 12px; line-height: 1.6; }

.explorer-menu {
  position: fixed; z-index: 200; min-width: 176px; padding: 5px;
  display: flex; flex-direction: column; gap: 1px;
  background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: 10px; box-shadow: var(--shadow-soft);
}
.explorer-menu button {
  display: flex; align-items: center; width: 100%; height: 30px; padding: 0 9px;
  border: 0; border-radius: 6px; background: transparent; color: var(--ink-2);
  font: inherit; font-size: 12px; text-align: left; cursor: pointer;
}
.explorer-menu button:hover { background: var(--surface-3); color: var(--ink); }
.explorer-menu button.danger:hover { background: color-mix(in srgb, var(--bad) 12%, transparent); color: var(--bad); }
.explorer-menu .menu-sep { height: 1px; margin: 4px 6px; background: var(--line); }
</style>
