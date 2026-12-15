<script setup>
import { computed, onMounted, ref } from 'vue'

const api = '/api'
const token = ref(localStorage.getItem('community_token') || '')
const user = ref(null)
const q = ref('')
const posts = ref([])
const meta = ref({ categories: [], stats: {}, hot_tags: [] })
const loading = ref(false)
const error = ref('')

async function request(path, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
  if (token.value) headers.Authorization = `Bearer ${token.value}`
  const response = await fetch(api + path, { ...options, headers })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.message || `HTTP ${response.status}`)
  return payload.data
}

async function loadMeta() {
  meta.value = await request('/meta')
}

async function search() {
  loading.value = true
  error.value = ''
  try {
    const data = await request(`/posts?q=${encodeURIComponent(q.value)}&page=1&page_size=20`)
    posts.value = data.items || []
  } catch (err) {
    error.value = String(err.message || err)
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  try {
    if (token.value) user.value = await request('/auth/me')
    await loadMeta()
    await search()
  } catch (err) {
    error.value = String(err.message || err)
  }
})

const totalStats = computed(() => [
  ['帖子', meta.value.stats.posts ?? 0],
  ['回复', meta.value.stats.replies ?? 0],
  ['用户', meta.value.stats.users ?? 0],
  ['点赞', meta.value.stats.likes ?? 0],
])
</script>

<template>
  <div class="community">
    <header class="hero">
      <h1>豪源讨论区</h1>
      <form class="search" role="search" @submit.prevent="search">
        <input v-model="q" type="search" placeholder="搜索话题、标签或内容" aria-label="搜索话题" />
        <button type="submit">搜索</button>
      </form>
      <p v-if="user">已登录：{{ user.username }}</p>
    </header>
    <section class="stats">
      <div v-for="[label, value] in totalStats" :key="label" class="stat">
        <b>{{ value }}</b><span>{{ label }}</span>
      </div>
    </section>
    <section class="tags">
      <span>热门标签：</span>
      <em v-for="[tag, count] in meta.hot_tags" :key="tag">{{ tag }} ({{ count }})</em>
    </section>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <ul class="post-list">
      <li v-for="post in posts" :key="post.id">
        <a :href="`/#/topics/${post.id}`">{{ post.pinned ? '📌 ' : '' }}{{ post.title }}</a>
        <small>{{ post.author_name }} · 回复 {{ post.reply_count }} · 赞 {{ post.likes }}</small>
      </li>
    </ul>
    <p v-if="loading">加载中…</p>
  </div>
</template>

<style scoped>
.community { max-width: 960px; margin: 0 auto; padding: 24px 16px; display: grid; gap: 18px; grid-template-columns: minmax(0, 1fr); }
.hero h1 { font-size: clamp(1.6rem, 4vw, 2.4rem); margin: 0 0 12px; text-wrap: balance; }
.search { display: flex; gap: 8px; min-width: 0; }
.search input { flex: 1; min-width: 0; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 10px; }
.search button { padding: 10px 18px; border: 0; border-radius: 10px; color: #fff; background: #2563eb; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 10px; }
.stat { padding: 12px; border: 1px solid #e2e8f0; border-radius: 12px; display: grid; gap: 4px; }
.stat b { font-size: 1.4rem; }
.tags { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.tags em { font-style: normal; background: #eff6ff; color: #1d4ed8; padding: 2px 8px; border-radius: 999px; }
.post-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
.post-list li { border: 1px solid #e2e8f0; border-radius: 12px; padding: 12px 14px; display: grid; gap: 4px; min-width: 0; }
.post-list a { color: #0f172a; font-weight: 700; text-decoration: none; overflow-wrap: anywhere; }
.post-list small { color: #64748b; }
@media (max-width: 390px) { .community { padding: 16px 12px; } }
</style>
