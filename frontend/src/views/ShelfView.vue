<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, type GenreLine, type Project, type StorageInfo } from '../api'
import { useAuthStore } from '../stores/auth'
import { STATUS_LABEL, lineMetaOf } from '../meta'
import NewProjectModal from '../components/NewProjectModal.vue'
import ImportTxtModal from '../components/ImportTxtModal.vue'
import StorageModal from '../components/StorageModal.vue'

const router = useRouter()
const auth = useAuthStore()

const projects = ref<Project[]>([])
const genreLines = ref<GenreLine[]>([])
const storage = ref<StorageInfo | null>(null)
const showNew = ref(false)
const showImport = ref(false)
const showStorage = ref(false)
const toast = ref('')
const loading = ref(true)
const loadError = ref('')

const STAGE_LABEL: Record<string, string> = {
  idea: '构思',
  concept: '深化',
  character_seed: '人物种子',
  plan_volumes: '分卷',
  plan_chapters: '章目录',
  chapter_frame: '章框架',
  draft: '初稿',
  review: '审查',
  finalize: '定稿',
}

const writingCount = computed(() => projects.value.filter((p) => p.status === 'writing').length)
const shortBooksDir = computed(() => {
  const dir = storage.value?.books_dir
  if (!dir) return '读取中…'
  return dir.length > 24 ? `…${dir.slice(-22)}` : dir
})

function lineName(id: string) {
  return lineMetaOf(id).name
}
function lineCls(id: string) {
  return lineMetaOf(id).cls
}
function openProject(p: Project) {
  router.push({ name: 'workspace', params: { id: p.id } })
}
function stageLabel(stage: string) {
  return STAGE_LABEL[stage] ?? stage
}
function statusLabel(status: string) {
  return STATUS_LABEL[status] ?? status
}
function formatWords(n: number) {
  if (!n) return '0 字'
  if (n >= 10000) return `${(n / 10000).toFixed(1)} 万字`
  return `${n} 字`
}
function progressOf(p: Project) {
  return Math.max(4, Math.round((p.stage_index / 8) * 100))
}
function coverStyle(p: Project) {
  const hue = lineMetaOf(p.genre_line).hue
  return {
    background: `linear-gradient(160deg, hsl(${hue} 32% 34%), hsl(${hue + 12} 36% 17%))`,
  }
}

function flash(msg: string) {
  toast.value = msg
  window.setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 2600)
}

async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const [list, meta, st] = await Promise.all([
      api<{ items: Project[] }>('/projects'),
      api<{ genre_lines: GenreLine[] }>('/meta'),
      api<StorageInfo>('/settings/storage'),
    ])
    projects.value = list.items
    genreLines.value = meta.genre_lines
    storage.value = st
  } catch (e) {
    loadError.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

function onCreated(p: Project) {
  showNew.value = false
  projects.value.unshift(p)
  flash(`已创建《${p.name}》，停在「构思」环节`)
}

function onImported(p: Project) {
  showImport.value = false
  projects.value.unshift(p)
  flash(`已导入《${p.name}》：${p.chapter_count} 章 / ${formatWords(p.word_count)}，直接进入章节工作区续写`)
}

async function onStorageUpdated(info: StorageInfo) {
  storage.value = info
  try {
    const list = await api<{ items: Project[] }>('/projects')
    projects.value = list.items
  } catch {
    /* 列表刷新失败时保留原列表，错误由下次加载呈现 */
  }
  flash('书稿目录已切换，书架按新目录显示')
}

async function logout() {
  try {
    await auth.logout()
  } finally {
    router.replace({ name: 'login' })
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="shelf-page">
    <header class="topbar">
      <div class="brand">
        <span class="seal">墨</span>
        <span class="brand-name">墨核<em>MoCore</em></span>
      </div>
      <span class="tb-sep">/</span>
      <span class="tb-title">我的书稿库</span>
      <div class="spacer"></div>

      <router-link to="/settings/rules" class="tb-link">规则包</router-link>
      <router-link to="/settings/models" class="tb-link">模型服务</router-link>
      <button class="storage-pill" :title="storage?.books_dir || ''" @click="showStorage = true">
        <span class="dot" :class="{ bad: storage && !storage.writable }"></span>
        <span>存储：{{ shortBooksDir }}</span>
      </button>
      <span class="user-chip">{{ auth.desktop ? '本地模式' : auth.user?.username }}</span>
      <button v-if="!auth.desktop" class="btn btn-text btn-sm" @click="logout">退出</button>
      <button class="btn btn-ghost btn-sm" title="导入 TXT 旧稿，按「第 N 章」自动切章作为新书继续写" @click="showImport = true">导入 TXT</button>
      <button class="btn btn-primary btn-sm" @click="showNew = true">＋ 新建作品</button>
    </header>

    <main class="shelf-wrap">
      <div class="shelf-head">
        <h1>我的书稿库</h1>
        <p class="sub">书稿是真源：纯文本、放在你自己的目录里，任何设备打开的都是同一份。</p>
      </div>

      <div v-if="loadError" class="error-text">{{ loadError }}</div>

      <template v-else-if="loading">
        <div class="skeleton-row">
          <div v-for="i in 3" :key="i" class="skeleton-card"></div>
        </div>
      </template>

      <template v-else-if="projects.length">
        <div class="stats">
          共 {{ projects.length }} 部作品<template v-if="writingCount"> · 写作中 {{ writingCount }} 部</template>
        </div>
        <div class="grid">
          <article
            v-for="p in projects"
            :key="p.id"
            class="book-card"
            role="button"
            tabindex="0"
            :title="`打开《${p.name}》工作台`"
            @click="openProject(p)"
            @keydown.enter="openProject(p)"
          >
            <div class="cover" :style="coverStyle(p)">
              <span class="cover-name">{{ p.name }}</span>
            </div>
            <div class="book-body">
              <h3 class="book-title" :title="p.name">{{ p.name }}</h3>
              <div class="book-tags">
                <span class="tag" :class="lineCls(p.genre_line)">{{ lineName(p.genre_line) }}</span>
                <span class="tag tag-gray">{{ statusLabel(p.status) }}</span>
                <span v-if="p.imported_from" class="tag tag-gray">旧稿导入</span>
              </div>
              <div class="book-meta">第 {{ p.chapter_count }} 章 · {{ formatWords(p.word_count) }}</div>
              <div class="book-stage"><span class="dot-ok"></span>{{ stageLabel(p.current_stage) }}</div>
              <div class="progress"><span :style="{ width: progressOf(p) + '%' }"></span></div>
            </div>
          </article>

          <button class="book-new" @click="showNew = true">
            <span class="plus">＋</span>
            <b>一句话开新书</b>
            <span class="bn-ex">「被逐出师门的杂役，要在宗门大比上给师兄洗冤……」</span>
            <span class="bn-cta">开始构思 →</span>
          </button>
        </div>
      </template>

      <div v-else class="empty">
        <div class="empty-seal">墨</div>
        <h2>书架还空着</h2>
        <p>写下第一句话，剩下的交给八环节流水线。</p>
        <div class="empty-actions">
          <button class="btn btn-primary" @click="showNew = true">＋ 新建第一部作品</button>
          <button class="btn btn-ghost" @click="showImport = true">导入 TXT 旧稿</button>
        </div>
      </div>
    </main>

    <NewProjectModal v-if="showNew" :genre-lines="genreLines" @close="showNew = false" @created="onCreated" />
    <ImportTxtModal v-if="showImport" :genre-lines="genreLines" @close="showImport = false" @imported="onImported" />
    <StorageModal v-if="showStorage" @close="showStorage = false" @updated="onStorageUpdated" />

    <transition name="fade">
      <div v-if="toast" class="toast">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.empty-actions {
  display: flex;
  gap: 10px;
  justify-content: center;
  flex-wrap: wrap;
}
.shelf-page {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 28px;
  border-bottom: 1px solid var(--line);
  background: rgba(251, 248, 242, 0.7);
  backdrop-filter: blur(6px);
  position: sticky;
  top: 0;
  z-index: 10;
}
.tb-sep {
  color: var(--line-strong);
}
.tb-title {
  font-size: 12.5px;
  color: var(--ink-2);
  letter-spacing: 0.04em;
}
.spacer {
  flex: 1;
}
.tb-link {
  font-size: 12.5px;
  color: var(--ink-2);
  padding: 4px 8px;
  border-radius: 6px;
}
.tb-link:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.storage-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12px;
  cursor: pointer;
}
.storage-pill:hover {
  border-color: var(--line-strong);
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--jade);
}
.dot.bad {
  background: var(--danger);
}
.user-chip {
  font-size: 12.5px;
  color: var(--ink-2);
}
.shelf-wrap {
  width: min(1180px, 100%);
  margin: 0 auto;
  padding: 34px 28px 64px;
}
.shelf-head h1 {
  font-size: 28px;
  font-weight: 700;
}
.shelf-head .sub {
  margin: 6px 0 0;
  color: var(--ink-2);
  font-size: 13px;
}
.stats {
  margin-top: 26px;
  font-size: 12.5px;
  color: var(--ink-3);
  letter-spacing: 0.02em;
}
.grid {
  margin-top: 14px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 20px;
}
.book-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(31, 29, 26, 0.03);
  transition: transform 0.15s, box-shadow 0.15s;
  cursor: pointer;
}
.book-card:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.book-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--shadow);
}
.cover {
  aspect-ratio: 3 / 4;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  position: relative;
}
.cover::after {
  content: '';
  position: absolute;
  inset: 10px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 4px;
  pointer-events: none;
}
.cover-name {
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 19px;
  line-height: 1.5;
  color: #f6efe0;
  text-align: center;
  letter-spacing: 0.02em;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.25);
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.book-body {
  padding: 12px 14px 14px;
}
.book-title {
  font-size: 16px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.book-tags {
  display: flex;
  gap: 6px;
  margin-top: 8px;
  flex-wrap: wrap;
}
.book-meta {
  margin-top: 9px;
  font-size: 12.5px;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}
.book-stage {
  margin-top: 6px;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-2);
}
.dot-ok {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--accent);
}
.progress {
  margin-top: 8px;
  height: 4px;
  border-radius: 2px;
  background: var(--surface-2);
  overflow: hidden;
}
.progress span {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 2px;
}
.book-new {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 280px;
  padding: 20px;
  border: 1.5px dashed var(--line-strong);
  border-radius: 12px;
  background: transparent;
  cursor: pointer;
  color: var(--ink-2);
  text-align: center;
  transition: border-color 0.15s, background 0.15s;
}
.book-new:hover {
  border-color: var(--accent);
  background: rgba(251, 248, 242, 0.6);
}
.book-new .plus {
  font-size: 30px;
  font-weight: 300;
  color: var(--ink-3);
  line-height: 1;
}
.book-new b {
  font-family: var(--font-serif);
  font-size: 15px;
  color: var(--ink);
}
.book-new .bn-ex {
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.7;
  max-width: 200px;
}
.book-new .bn-cta {
  font-size: 12.5px;
  color: var(--accent);
}
.empty {
  margin-top: 70px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 10px;
}
.empty-seal {
  width: 54px;
  height: 54px;
  border-radius: 12px;
  background: var(--accent-soft);
  color: var(--accent);
  display: grid;
  place-items: center;
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 26px;
}
.empty h2 {
  font-size: 22px;
}
.empty p {
  margin: 0 0 8px;
  color: var(--ink-2);
}
.skeleton-row {
  margin-top: 26px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 20px;
}
.skeleton-card {
  height: 280px;
  border-radius: 12px;
  background: linear-gradient(90deg, var(--surface-2) 25%, var(--surface) 37%, var(--surface-2) 63%);
  background-size: 400% 100%;
  animation: shimmer 1.4s ease infinite;
}
@keyframes shimmer {
  0% {
    background-position: 100% 0;
  }
  100% {
    background-position: 0 0;
  }
}
.toast {
  position: fixed;
  left: 50%;
  bottom: 28px;
  transform: translateX(-50%);
  background: var(--ink);
  color: #f6efe0;
  padding: 9px 18px;
  border-radius: 999px;
  font-size: 13px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.2);
  z-index: 80;
}
@media (max-width: 720px) {
  .topbar {
    padding: 10px 14px;
    gap: 8px;
    flex-wrap: wrap;
  }
  .tb-sep,
  .tb-title,
  .user-chip {
    display: none;
  }
  .storage-pill {
    max-width: 46vw;
    padding: 0 10px;
  }
  .storage-pill span:last-child {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .shelf-wrap {
    padding: 22px 16px 48px;
  }
  .grid {
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 14px;
  }
}
</style>
