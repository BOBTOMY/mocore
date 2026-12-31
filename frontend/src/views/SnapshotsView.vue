<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api, type Project, type SnapshotInfo, type SnapshotListResult, type SnapshotRestoreResult } from '../api'
import { fmtDateTime } from '../meta'

const route = useRoute()
const projectId = computed(() => String(route.params.id))
const workspaceLink = computed(() => ({ name: 'workspace', params: { id: projectId.value } }))
const ledgerLink = computed(() => ({ name: 'ledger', params: { id: projectId.value } }))

const loading = ref(true)
const loadError = ref('')
const project = ref<Project | null>(null)
const items = ref<SnapshotInfo[]>([])
const maxSnap = ref(30)

const note = ref('')
const creating = ref(false)
const busyId = ref<string | null>(null)
const confirmRestoreId = ref<string | null>(null)
const confirmDeleteId = ref<string | null>(null)
let confirmTimer: number | null = null

const toast = ref('')
const toastBad = ref(false)
let toastTimer: number | null = null

function showToast(msg: string, bad = false) {
  toast.value = msg
  toastBad.value = bad
  if (toastTimer) window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = ''), 3400)
}

function fmtSize(n: number): string {
  if (!n || n < 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

function armConfirm(kind: 'restore' | 'delete', id: string) {
  if (kind === 'restore') {
    confirmDeleteId.value = null
    confirmRestoreId.value = confirmRestoreId.value === id ? null : id
  } else {
    confirmRestoreId.value = null
    confirmDeleteId.value = confirmDeleteId.value === id ? null : id
  }
  if (confirmTimer) window.clearTimeout(confirmTimer)
  confirmTimer = window.setTimeout(() => {
    confirmRestoreId.value = null
    confirmDeleteId.value = null
  }, 4500)
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [p, list] = await Promise.all([
      api<Project>(`/projects/${projectId.value}`),
      api<SnapshotListResult>(`/projects/${projectId.value}/snapshots`),
    ])
    project.value = p
    items.value = list.items
    maxSnap.value = list.max
  } catch (e: any) {
    loadError.value = e?.message || '读取快照失败'
  } finally {
    loading.value = false
  }
}

async function create() {
  if (creating.value) return
  creating.value = true
  try {
    const s = await api<SnapshotInfo>(`/projects/${projectId.value}/snapshots`, {
      method: 'POST',
      body: JSON.stringify({ note: note.value.trim() }),
    })
    items.value.unshift(s)
    if (items.value.length > maxSnap.value) items.value = items.value.slice(0, maxSnap.value)
    note.value = ''
    showToast(`已创建快照 ${s.id}（${fmtSize(s.size)}）`)
  } catch (e: any) {
    showToast(e?.message || '创建快照失败', true)
  } finally {
    creating.value = false
  }
}

async function restore(s: SnapshotInfo) {
  if (busyId.value) return
  if (confirmRestoreId.value !== s.id) {
    armConfirm('restore', s.id)
    return
  }
  confirmRestoreId.value = null
  busyId.value = s.id
  try {
    const res = await api<SnapshotRestoreResult>(`/projects/${projectId.value}/snapshots/${s.id}/restore`, { method: 'POST' })
    project.value = res.project
    showToast(`已恢复到 ${s.id}，当前书稿与章节状态已回滚`)
    await load()
  } catch (e: any) {
    showToast(e?.message || '恢复快照失败', true)
  } finally {
    busyId.value = null
  }
}

async function remove(s: SnapshotInfo) {
  if (busyId.value) return
  if (confirmDeleteId.value !== s.id) {
    armConfirm('delete', s.id)
    return
  }
  confirmDeleteId.value = null
  busyId.value = s.id
  try {
    await api(`/projects/${projectId.value}/snapshots/${s.id}`, { method: 'DELETE' })
    items.value = items.value.filter((x) => x.id !== s.id)
    showToast('已删除快照')
  } catch (e: any) {
    showToast(e?.message || '删除快照失败', true)
  } finally {
    busyId.value = null
  }
}

onMounted(load)
</script>

<template>
  <div class="sn-page">
    <header class="ws-top">
      <router-link :to="workspaceLink" class="back">← 工作台</router-link>
      <span class="divider"></span>
      <template v-if="project">
        <span class="book-name">{{ project.name }}</span>
        <span class="slash">/</span>
      </template>
      <h1 class="ws-title">快照备份</h1>
      <span class="tag tag-gray">共 {{ items.length }} / {{ maxSnap }} 份</span>
      <div class="spacer"></div>
      <router-link :to="ledgerLink" class="back">记忆库</router-link>
    </header>

    <div v-if="loading" class="ws-loading">正在打开快照备份…</div>
    <div v-else-if="loadError" class="ws-error">
      <p>{{ loadError }}</p>
      <button class="btn btn-ghost" @click="load">重试</button>
    </div>

    <main v-else class="sn-body">
      <section class="sn-intro">
        <p>
          快照会把当前作品的 <code class="sn-code">project.yaml</code>、锚点、阶段规划、章节、四本账与运行状态打成一个 zip，保存在作品目录的
          <code class="sn-code">snapshots/</code> 里（每个作品最多保留 {{ maxSnap }} 份，最旧的自动清掉）。
        </p>
        <p>
          <strong>恢复</strong>会用快照里的内容覆盖当前书稿和章节状态（快照本身、已导出的 TXT 不受影响）。恢复不可撤销，建议先为当前状态留一份快照。
        </p>
      </section>

      <section class="sn-create">
        <input
          v-model="note"
          class="input sn-note"
          maxlength="80"
          placeholder="备注（可留空），比如：定稿第 1 章后 / 大改分卷前"
          @keydown.enter="create"
        />
        <button class="btn btn-primary" :disabled="creating" @click="create">
          {{ creating ? '正在打包…' : '创建快照' }}
        </button>
      </section>

      <div v-if="!items.length" class="sn-empty">
        <p>还没有快照。</p>
        <p>写到一个稳定节点（某章定稿、一卷写完、准备大改前）时，点上面的「创建快照」留一份底稿，改坏了随时能退回来。</p>
      </div>

      <ul v-else class="sn-list">
        <li v-for="s in items" :key="s.id" class="sn-card">
          <div class="sn-card-head">
            <div class="sn-title-row">
              <span class="sn-note-text" :class="{ muted: !s.note }">{{ s.note || '未填写备注' }}</span>
              <span class="tag tag-gray">已定稿 {{ s.chapter_count }} 章 · {{ s.word_count }} 字</span>
            </div>
            <div class="sn-meta">
              <span>{{ fmtDateTime(s.created_at) }}</span>
              <span class="sn-dot">·</span>
              <code class="sn-code">{{ s.id }}</code>
              <span class="sn-dot">·</span>
              <span>{{ fmtSize(s.size) }} / {{ s.files }} 个文件</span>
              <span v-if="s.exists === false" class="tag tag-gold">文件缺失</span>
            </div>
          </div>
          <div class="sn-actions">
            <button
              class="btn btn-ghost btn-sm"
              :class="{ 'sn-danger': confirmRestoreId === s.id }"
              :disabled="!!busyId || s.exists === false"
              @click="restore(s)"
            >
              {{ busyId === s.id ? '处理中…' : confirmRestoreId === s.id ? '再点一次确认恢复（会覆盖当前书稿）' : '恢复此快照' }}
            </button>
            <button
              class="btn btn-text btn-sm sn-del"
              :class="{ armed: confirmDeleteId === s.id }"
              :disabled="!!busyId"
              @click="remove(s)"
            >
              {{ confirmDeleteId === s.id ? '再点一次确认删除' : '删除' }}
            </button>
          </div>
        </li>
      </ul>
    </main>

    <transition name="fade">
      <div v-if="toast" class="toast" :class="{ bad: toastBad }">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.sn-page {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.ws-top {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 26px;
  border-bottom: 1px solid var(--line);
  background: rgba(251, 248, 242, 0.78);
  backdrop-filter: blur(6px);
  position: sticky;
  top: 0;
  z-index: 20;
}
.back {
  color: var(--ink-2);
  font-size: 13px;
  white-space: nowrap;
}
.back:hover {
  color: var(--ink);
}
.divider {
  width: 1px;
  height: 16px;
  background: var(--line);
}
.book-name {
  font-size: 13px;
  color: var(--ink-2);
  white-space: nowrap;
}
.slash {
  color: var(--ink-3);
}
.ws-title {
  font-size: 18px;
  font-weight: 700;
  white-space: nowrap;
}
.spacer {
  flex: 1;
}
.ws-loading,
.ws-error {
  padding: 80px 24px;
  text-align: center;
  color: var(--ink-2);
}
.ws-error p {
  margin-bottom: 14px;
}

.sn-body {
  width: min(880px, 100%);
  margin: 0 auto;
  padding: 20px 26px 80px;
}
.sn-intro {
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 3px solid var(--jade);
  border-radius: 10px;
  padding: 12px 16px;
  margin-bottom: 16px;
}
.sn-intro p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--ink-2);
}
.sn-intro p + p {
  margin-top: 6px;
}
.sn-code {
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 1px 5px;
  color: var(--ink-2);
}

.sn-create {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 18px;
}
.sn-note {
  flex: 1;
  min-width: 0;
}

.sn-empty {
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  padding: 38px 22px;
  text-align: center;
  color: var(--ink-3);
  font-size: 13px;
  line-height: 1.9;
}
.sn-empty p {
  margin: 0;
  max-width: 520px;
  margin-inline: auto;
}

.sn-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sn-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 14px 16px 12px;
  box-shadow: 0 1px 2px rgba(31, 29, 26, 0.03);
}
.sn-card-head {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.sn-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.sn-note-text {
  font-family: var(--font-serif);
  font-size: 15.5px;
  font-weight: 700;
  color: var(--ink);
}
.sn-note-text.muted {
  color: var(--ink-3);
  font-weight: 500;
  font-size: 14px;
}
.sn-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  color: var(--ink-3);
}
.sn-dot {
  color: var(--line-strong);
}
.sn-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--line);
}
.sn-danger {
  color: var(--danger);
  border-color: var(--danger);
  background: var(--danger-soft);
}
.sn-del {
  color: var(--ink-3);
  margin-left: auto;
}
.sn-del:hover:not(:disabled) {
  color: var(--danger);
}
.sn-del.armed {
  color: var(--danger);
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
  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.2);
  z-index: 80;
  max-width: calc(100vw - 40px);
  text-align: center;
}
.toast.bad {
  background: var(--danger);
}

@media (max-width: 760px) {
  .ws-top {
    padding: 10px 14px;
    gap: 8px;
  }
  .book-name,
  .slash {
    display: none;
  }
  .sn-body {
    padding: 14px 14px 64px;
  }
  .sn-create {
    flex-direction: column;
    align-items: stretch;
  }
  .sn-del {
    margin-left: 0;
  }
}
</style>
