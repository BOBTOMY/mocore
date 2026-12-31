<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, type RuleDetail, type RuleInfo, type RuleListResult } from '../api'
import { fmtDateTime } from '../meta'

const loading = ref(true)
const loadError = ref('')
const items = ref<RuleInfo[]>([])
const customDir = ref('')
const editedCount = ref(0)

const selectedName = ref('')
const detail = ref<RuleDetail | null>(null)
const draft = ref('')
const loadingDetail = ref(false)
const detailError = ref('')
const saving = ref(false)
const resetting = ref(false)
const confirmReset = ref(false)
let confirmTimer: number | null = null

const toast = ref('')
const toastBad = ref(false)
let toastTimer: number | null = null

function showToast(msg: string, bad = false) {
  toast.value = msg
  toastBad.value = bad
  if (toastTimer) window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = ''), 3200)
}

const dirty = computed(() => !!detail.value && draft.value.trim() !== detail.value.content.trim())
const charCount = computed(() => draft.value.trim().length)

const groups = computed(() => {
  const order: string[] = []
  const map = new Map<string, { stage: string; label: string; items: RuleInfo[] }>()
  for (const it of items.value) {
    if (!map.has(it.stage)) {
      map.set(it.stage, { stage: it.stage, label: it.stage_label, items: [] })
      order.push(it.stage)
    }
    map.get(it.stage)!.items.push(it)
  }
  return order.map((k) => map.get(k)!)
})

function applyItem(info: RuleInfo) {
  const i = items.value.findIndex((x) => x.name === info.name)
  if (i >= 0) items.value[i] = { ...items.value[i], ...info }
  editedCount.value = items.value.filter((x) => x.edited).length
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const res = await api<RuleListResult>('/rules')
    items.value = res.items
    customDir.value = res.custom_dir
    editedCount.value = res.edited_count
    loading.value = false
    const keep = selectedName.value && res.items.some((x) => x.name === selectedName.value) ? selectedName.value : res.items[0]?.name
    if (keep) await select(keep, true)
  } catch (e: any) {
    loading.value = false
    loadError.value = e?.message || '读取规则包失败'
  }
}

async function select(name: string, force = false) {
  if (!force && name === selectedName.value) return
  if (!force && dirty.value) showToast('已放弃未保存的修改')
  selectedName.value = name
  confirmReset.value = false
  loadingDetail.value = true
  detailError.value = ''
  try {
    const res = await api<RuleDetail>(`/rules/${encodeURIComponent(name)}`)
    detail.value = res
    draft.value = res.content.trim()
    applyItem(res)
  } catch (e: any) {
    detailError.value = e?.message || '读取规则包内容失败'
    detail.value = null
  } finally {
    loadingDetail.value = false
  }
}

async function save() {
  if (!detail.value || saving.value) return
  const content = draft.value.trim()
  if (!content) {
    showToast('规则包内容不能为空', true)
    return
  }
  saving.value = true
  try {
    const res = await api<RuleDetail>(`/rules/${encodeURIComponent(detail.value.name)}`, {
      method: 'PUT',
      body: JSON.stringify({ content }),
    })
    detail.value = res
    draft.value = res.content.trim()
    applyItem(res)
    showToast(res.edited ? '已保存自定义规则包，下一次生成 / 修订立即生效' : '内容与内置规则一致，已按内置版本处理')
  } catch (e: any) {
    showToast(e?.message || '保存失败', true)
  } finally {
    saving.value = false
  }
}

function revertDraft() {
  if (detail.value) draft.value = detail.value.content.trim()
}

async function resetBuiltin() {
  if (!detail.value || resetting.value) return
  if (!confirmReset.value) {
    confirmReset.value = true
    if (confirmTimer) window.clearTimeout(confirmTimer)
    confirmTimer = window.setTimeout(() => (confirmReset.value = false), 4000)
    return
  }
  confirmReset.value = false
  resetting.value = true
  try {
    const res = await api<RuleDetail>(`/rules/${encodeURIComponent(detail.value.name)}`, { method: 'DELETE' })
    detail.value = res
    draft.value = res.content.trim()
    applyItem(res)
    showToast('已恢复为内置规则')
  } catch (e: any) {
    showToast(e?.message || '恢复内置失败', true)
  } finally {
    resetting.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="rl-page">
    <header class="ws-top">
      <router-link to="/" class="back">← 书架</router-link>
      <span class="divider"></span>
      <h1 class="ws-title">规则包</h1>
      <span class="tag" :class="editedCount > 0 ? 'tag-gold' : 'tag-gray'">已自定义 {{ editedCount }}</span>
      <div class="spacer"></div>
      <router-link to="/settings/models" class="back">模型服务</router-link>
    </header>

    <div v-if="loading" class="ws-loading">正在读取规则包…</div>
    <div v-else-if="loadError" class="ws-error">
      <p>{{ loadError }}</p>
      <button class="btn btn-ghost" @click="load">重试</button>
    </div>

    <main v-else class="rl-body">
      <p class="rl-intro">
        每个生成环节（构思 → 定稿 → 账本回写）都按「通用 + 线路」加载对应的规则包。在这里改一份即只覆盖同名文件，保存后写进
        <code class="rl-path">{{ customDir }}</code>，下一次生成 / 修订立即生效；不改的继续用内置。删掉或「恢复内置」即还原。
      </p>

      <div class="rl-grid">
        <aside class="rl-side">
          <div v-for="g in groups" :key="g.stage" class="rl-group">
            <div class="rl-group-title">{{ g.label }}</div>
            <button
              v-for="it in g.items"
              :key="it.name"
              class="rl-item"
              :class="{ active: it.name === selectedName }"
              @click="select(it.name)"
            >
              <span class="rl-item-main">
                <span class="rl-item-title">{{ it.title }}</span>
                <span class="rl-item-sub">{{ it.line_label }} · {{ it.name }}</span>
              </span>
              <span v-if="it.edited" class="tag tag-gold rl-badge">已自定义</span>
            </button>
          </div>
        </aside>

        <section class="rl-main">
          <div v-if="loadingDetail" class="rl-placeholder">读取中…</div>
          <div v-else-if="detailError" class="rl-placeholder">
            <p>{{ detailError }}</p>
            <button class="btn btn-ghost btn-sm" @click="select(selectedName, true)">重试</button>
          </div>
          <template v-else-if="detail">
            <div class="rl-main-head">
              <div>
                <h2 class="rl-main-title">{{ detail.title }}</h2>
                <div class="rl-main-meta">
                  <code class="rl-file">{{ detail.name }}</code>
                  <span class="tag" :class="detail.edited ? 'tag-gold' : 'tag-gray'">{{ detail.edited ? '已自定义覆盖' : '内置规则' }}</span>
                  <span class="tag tag-gray">{{ detail.stage_label }} · {{ detail.line_label }}</span>
                  <span v-if="detail.updated_at" class="rl-updated">{{ fmtDateTime(detail.updated_at) }}</span>
                </div>
              </div>
            </div>

            <div v-if="detailError" class="error-text">{{ detailError }}</div>

            <textarea
              v-model="draft"
              class="rl-editor"
              spellcheck="false"
              aria-label="规则包内容"
              placeholder="以「# 标题」开头，下面写规则正文…"
            ></textarea>

            <div class="rl-foot">
              <span class="rl-count" :class="{ over: detail.max_chars && charCount > detail.max_chars }">
                {{ charCount }} / {{ detail.max_chars }} 字
              </span>
              <span v-if="dirty" class="tag tag-gold">有未保存修改</span>
              <span v-else-if="detail.edited" class="tag tag-jade">与自定义版本一致</span>
              <div class="spacer"></div>
              <button v-if="dirty" class="btn btn-text btn-sm" :disabled="saving || resetting" @click="revertDraft">撤销修改</button>
              <button
                class="btn btn-ghost btn-sm"
                :class="{ 'rl-danger': confirmReset }"
                :disabled="!detail.edited || saving || resetting"
                :title="detail.edited ? '删除自定义覆盖，恢复为内置规则' : '当前就是内置规则'"
                @click="resetBuiltin"
              >
                {{ resetting ? '恢复中…' : confirmReset ? '再点一次确认恢复内置' : '恢复内置' }}
              </button>
              <button class="btn btn-primary btn-sm" :disabled="!dirty || saving || charCount === 0" @click="save">
                {{ saving ? '保存中…' : '保存自定义' }}
              </button>
            </div>
            <p class="rl-tip">
              保存的是整份规则包：第一行需保留「# 标题」样式；改动只影响同名文件（例如只改爽感线初稿，不会影响质感线 / 情感女频线或其它环节）。
            </p>
          </template>
          <div v-else class="rl-placeholder">从左侧选择一份规则包</div>
        </section>
      </div>
    </main>

    <transition name="fade">
      <div v-if="toast" class="toast" :class="{ bad: toastBad }">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.rl-page {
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

.rl-body {
  width: min(1180px, 100%);
  margin: 0 auto;
  padding: 18px 26px 72px;
}
.rl-intro {
  margin: 0 0 16px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--ink-2);
}
.rl-path,
.rl-file {
  font-family: var(--font-mono);
  font-size: 12px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 1px 6px;
  color: var(--ink-2);
  word-break: break-all;
}
.rl-grid {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.rl-side {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px 8px;
  max-height: calc(100vh - 160px);
  overflow-y: auto;
  position: sticky;
  top: 68px;
}
.rl-group + .rl-group {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.rl-group-title {
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--ink-3);
  padding: 2px 8px 4px;
}
.rl-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  text-align: left;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 8px;
  padding: 6px 8px;
  cursor: pointer;
}
.rl-item:hover {
  background: var(--surface-2);
}
.rl-item.active {
  background: var(--accent-soft);
  border-color: var(--accent);
}
.rl-item-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.rl-item-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rl-item-sub {
  font-size: 11px;
  color: var(--ink-3);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rl-badge {
  flex: none;
  font-size: 10.5px;
  padding: 0 6px;
}

.rl-main {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 18px 20px 16px;
  box-shadow: var(--shadow);
  min-height: 420px;
}
.rl-main-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.rl-main-title {
  font-size: 18px;
  font-weight: 700;
  margin: 0 0 6px;
}
.rl-main-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.rl-updated {
  font-size: 12px;
  color: var(--ink-3);
}
.rl-editor {
  width: 100%;
  min-height: 460px;
  resize: vertical;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 14px 16px;
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.8;
  color: var(--ink);
  outline: none;
  white-space: pre-wrap;
}
.rl-editor:focus {
  border-color: var(--accent);
  background: var(--surface);
}
.rl-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.rl-count {
  font-size: 12px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
}
.rl-count.over {
  color: var(--danger);
  font-weight: 600;
}
.rl-danger {
  color: var(--danger);
  border-color: var(--danger);
}
.rl-tip {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
}
.rl-placeholder {
  padding: 120px 16px;
  text-align: center;
  color: var(--ink-3);
  font-size: 13px;
}
.rl-placeholder p {
  margin: 0 0 12px;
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
  max-width: calc(100vw - 40px);
  text-align: center;
}
.toast.bad {
  background: var(--danger);
}

@media (max-width: 860px) {
  .ws-top {
    padding: 10px 14px;
    gap: 8px;
  }
  .rl-body {
    padding: 14px 14px 64px;
  }
  .rl-grid {
    grid-template-columns: 1fr;
    gap: 12px;
  }
  .rl-side {
    position: static;
    max-height: 236px;
  }
  .rl-main {
    padding: 14px 14px 12px;
  }
  .rl-editor {
    min-height: 360px;
  }
}
</style>
