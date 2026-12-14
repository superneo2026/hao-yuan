<script setup>
import { computed, ref } from 'vue'
import KModal from './KModal.vue'
import KbIcon from '../KbIcon.vue'

const props = defineProps({
  link: { type: String, default: '' },
  title: { type: String, default: '' },
  settings: { type: Object, default: () => ({}) },
  canComment: { type: Boolean, default: true }
})

const emit = defineEmits(['close', 'update-settings', 'copy'])
const member = ref('')

const collaborators = computed(() => props.settings?.collaborators || [])
const linkAccess = computed(() => props.settings?.linkAccess || 'team')
const allowComment = computed(() => props.settings?.allowComment !== false)
const copySource = computed(() => props.settings?.copySource !== false)

function set(key, value) {
  emit('update-settings', { [key]: value })
}

function addMember() {
  const name = member.value.trim()
  if (!name) return
  if (!collaborators.value.includes(name)) set('collaborators', [...collaborators.value, name])
  member.value = ''
}

function removeMember(name) {
  set('collaborators', collaborators.value.filter((item) => item !== name))
}
</script>

<template>
  <KModal title="分享" icon="share" width="500px" @close="emit('close')">
    <div class="share-link">
      <span class="share-link-text">{{ link }}</span>
      <button type="button" class="kbtn primary sm" @click="emit('copy', link)"><KbIcon name="copy" :size="14" /> 复制链接</button>
    </div>

    <div class="kfield">
      <span>获得链接的人</span>
      <div class="klist">
        <button type="button" class="klist-item" :class="{ active: linkAccess === 'team' }" @click="set('linkAccess', 'team')">
          <KbIcon name="users" :size="16" />
          <span class="sp">获得链接的人可阅读</span>
          <KbIcon v-if="linkAccess === 'team'" name="check" :size="14" />
        </button>
        <button type="button" class="klist-item" :class="{ active: linkAccess === 'private' }" @click="set('linkAccess', 'private')">
          <KbIcon name="lock" :size="16" />
          <span class="sp">仅自己可见</span>
          <KbIcon v-if="linkAccess === 'private'" name="check" :size="14" />
        </button>
      </div>
    </div>

    <div class="kfield">
      <span>协作人</span>
      <div class="krow">
        <input v-model="member" class="kinput" placeholder="输入姓名后回车添加" @keydown.enter.prevent="addMember" />
        <button type="button" class="kbtn sm" @click="addMember">添加</button>
      </div>
      <div v-if="collaborators.length" class="share-members">
        <span v-for="name in collaborators" :key="name" class="kchip">
          <span class="share-avatar">{{ name.slice(0, 1).toUpperCase() }}</span>
          {{ name }}
          <button type="button" class="share-remove" @click="removeMember(name)"><KbIcon name="close" :size="11" /></button>
        </span>
      </div>
      <p v-else class="khint">协作者信息保存在文档设置中，用于标记谁参与了这篇文档。</p>
    </div>

    <div class="share-toggles">
      <div class="share-toggle">
        <span>允许评论</span>
        <button type="button" class="kswitch" :class="{ on: allowComment }" @click="set('allowComment', !allowComment)"><i></i></button>
      </div>
      <div class="share-toggle">
        <span>复制时显示出处</span>
        <button type="button" class="kswitch" :class="{ on: copySource }" @click="set('copySource', !copySource)"><i></i></button>
      </div>
    </div>

    <template #footer>
      <span class="share-title">{{ title }}</span>
      <span class="sp"></span>
      <button type="button" class="kbtn primary" @click="emit('close')">完成</button>
    </template>
  </KModal>
</template>

<style scoped>
.share-link { display: flex; align-items: center; gap: 10px; padding: 9px 10px 9px 12px; margin-bottom: 16px; border-radius: 10px; background: var(--kb-bg-2); border: 1px solid var(--kb-line-soft); }
.share-link-text { flex: 1; min-width: 0; font-size: 12.5px; color: var(--kb-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.share-members { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.share-avatar { width: 16px; height: 16px; display: grid; place-items: center; border-radius: 50%; background: var(--kb-blue); color: #fff; font-size: 10px; font-weight: 700; }
.share-remove { border: none; background: transparent; color: var(--kb-faint); cursor: pointer; display: grid; place-items: center; padding: 0; }
.share-toggles { display: flex; flex-direction: column; gap: 10px; margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--kb-line-soft); }
.share-toggle { display: flex; align-items: center; justify-content: space-between; font-size: 13.5px; }
.share-title { font-size: 12.5px; color: var(--kb-faint); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
