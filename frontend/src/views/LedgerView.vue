<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  api,
  type LedgerConfirm,
  type LedgerDeleteResult,
  type LedgerEntry,
  type LedgerKind,
  type LedgerListResult,
  type LedgerMutationResult,
  type LedgerSummary,
  type Project,
  type Provider,
  type RouteRef,
  type RoutesConfig,
} from '../api'
import {
  CHAR_STATUS_LABEL,
  CONFIRM_LABEL,
  FACT_STATUS_LABEL,
  FORESHADOW_STATUS_LABEL,
  LEDGER_KINDS,
  LEDGER_LABEL,
  ledgerTitle,
  sourceLabel,
} from '../ledger'
import { fmtDateTime } from '../meta'

const route = useRoute()
const projectId = computed(() => String(route.params.id))
const workspaceLink = computed(() => ({ name: 'workspace', params: { id: projectId.value } }))

const loading = ref(true)
const loadError = ref('')
const project = ref<Project | null>(null)
const summary = ref<LedgerSummary | null>(null)
const routesCfg = ref<RoutesConfig | null>(null)
const providers = ref<Provider[]>([])

const kind = ref<LedgerKind>('characters')
const confirmFilter = ref<'' | LedgerConfirm>('')
const q = ref('')
const items = ref<LedgerEntry[]>([])
const listLoading = ref(false)
const busyId = ref<string | null>(null)
const confirmDeleteId = ref<string | null>(null)
let deleteTimer: number | null = null

const toast = ref('')
const toastBad = ref(false)

/* ---------------------------------------------------------- 手动新增 / 编辑 */
interface FieldDef {
  key: string
  label: string
  type: 'text' | 'textarea' | 'number' | 'select' | 'list'
  options?: { value: string; label: string }[]
  placeholder?: string
  hint?: string
}

const FORMS: Record<LedgerKind, FieldDef[]> = {
  characters: [
    { key: 'name', label: '姓名', type: 'text', placeholder: '与正文一致的标准姓名' },
    { key: 'role', label: '身份', type: 'text', placeholder: '如：外门杂役 / 执法堂执事' },
    { key: 'faction', label: '阵营', type: 'text', placeholder: '没有可留空' },
    {
      key: 'status',
      label: '状态',
      type: 'select',
      options: [
        { value: 'active', label: '在场' },
        { value: 'dead', label: '已身亡' },
        { value: 'missing', label: '失踪' },
      ],
    },
    { key: 'aliases', label: '别名 / 称呼', type: 'list', hint: '一行一个，只放正文里出现过的称呼' },
    { key: 'immutable_traits', label: '不变特征', type: 'list', hint: '一行一条，如：不隔夜报仇，先立规矩再掀桌' },
    { key: 'mutable_traits', label: '可变表现', type: 'list', hint: '一行一条' },
    { key: 'current_state', label: '当前状态', type: 'textarea', placeholder: '最近一次出场结束时的处境 / 状态' },
    { key: 'first_chapter', label: '首次出场章', type: 'number', placeholder: '如 1' },
    { key: 'last_seen_chapter', label: '最近出场章', type: 'number', placeholder: '如 1' },
  ],
  facts: [
    { key: 'subject', label: '主体', type: 'text', placeholder: '人名 / 物品 / 组织' },
    { key: 'predicate', label: '谓语', type: 'text', placeholder: '持有 / 失去 / 知晓 / 约定 / 揭晓 …' },
    { key: 'object', label: '客体', type: 'text', placeholder: '简短名词或从句' },
    { key: 'chapter', label: '发生章', type: 'number', placeholder: '如 1' },
    {
      key: 'status',
      label: '状态',
      type: 'select',
      options: [
        { value: 'active', label: '有效' },
        { value: 'invalidated', label: '已失效' },
      ],
    },
    { key: 'tags', label: '标签', type: 'list', hint: '一行一个，如：物品 / 身份 / 关系 / 规则 / 秘密' },
    { key: 'note', label: '备注', type: 'textarea' },
  ],
  foreshadows: [
    { key: 'name', label: '伏笔名', type: 'text', placeholder: '简短、可检索，如：碎玉牌旧痕' },
    {
      key: 'status',
      label: '状态',
      type: 'select',
      options: [
        { value: 'pending', label: '待收' },
        { value: 'hidden', label: '未埋' },
        { value: 'paid', label: '已收' },
        { value: 'abandoned', label: '已废弃' },
      ],
    },
    { key: 'planted_chapter', label: '埋设章', type: 'number' },
    { key: 'due_chapter', label: '预计回收章', type: 'number' },
    { key: 'payoff_chapter', label: '实际回收章', type: 'number' },
    { key: 'payoff_direction', label: '回收方向', type: 'textarea', placeholder: '后面打算怎么回收' },
    { key: 'forbidden_reveal', label: '禁泄信息', type: 'textarea', placeholder: '在此之前绝不能提前泄露的信息' },
  ],
  summaries: [
    { key: 'chapter', label: '章号', type: 'number', placeholder: '如 1' },
    { key: 'title', label: '章节标题', type: 'text' },
    { key: 'events', label: '关键事件', type: 'list', hint: '一行一件，按时间顺序' },
    { key: 'character_changes', label: '人物变化', type: 'list', hint: '一行一条，如：沈昼：从杂役到执法堂当差' },
    { key: 'mainline_progress', label: '主线推进', type: 'textarea' },
    { key: 'foreshadow_handled', label: '伏笔处理', type: 'list', hint: '一行一个伏笔名' },
    { key: 'hook', label: '章末钩子', type: 'text', placeholder: '停在哪里 + 钩子类型' },
  ],
}

const modalOpen = ref(false)
const modalKind = ref<LedgerKind>('characters')
const editingId = ref<string | null>(null)
const form = reactive<Record<string, any>>({})
const saving = ref(false)
const modalError = ref('')

const modalFields = computed(() => FORMS[modalKind.value])
const modalTitle = computed(() => `${editingId.value ? '编辑' : '新增'}${LEDGER_LABEL[modalKind.value]}`)

const summaryRoute = computed(() => {
  const cfg = routesCfg.value
  if (!cfg) return { label: '未配置模型', ready: false }
  const ref: RouteRef | null = cfg.mode === 'unified' ? cfg.unified : cfg.routes.summary ?? cfg.unified
  if (!ref) return { label: '未配置模型', ready: false }
  const prov = providers.value.find((p) => p.id === ref.provider)
  const label = prov ? `${prov.name} · ${ref.model}` : `${ref.provider} · ${ref.model}`
  const ready = !!prov && (prov.protocol === 'ollama' || prov.has_key)
  return { label, ready }
})

const filterChips = computed(() => {
  const c = summary.value?.counts[kind.value] ?? { total: 0, pending: 0, confirmed: 0, rejected: 0 }
  return [
    { value: '' as const, label: '全部', n: c.total },
    { value: 'pending' as const, label: '待确认', n: c.pending },
    { value: 'confirmed' as const, label: '已确认', n: c.confirmed },
    { value: 'rejected' as const, label: '已驳回', n: c.rejected },
  ]
})

function flash(msg: string, bad = false) {
  toast.value = msg
  toastBad.value = bad
  window.setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 2600)
}

function badgeClass(state: string): string {
  if (state === 'confirmed') return 'badge-jade'
  if (state === 'rejected') return 'badge-gray'
  return 'badge-gold'
}

function defaultForm(k: LedgerKind): Record<string, any> {
  const out: Record<string, any> = {}
  for (const f of FORMS[k]) {
    if (f.type === 'list') out[f.key] = ''
    else if (f.type === 'select') out[f.key] = f.options?.[0]?.value ?? ''
    else out[f.key] = ''
  }
  if (k === 'characters') out.status = 'active'
  if (k === 'facts') out.status = 'active'
  if (k === 'foreshadows') out.status = 'pending'
  return out
}

function formFromEntry(k: LedgerKind, it: LedgerEntry): Record<string, any> {
  const out: Record<string, any> = {}
  for (const f of FORMS[k]) {
    const v = (it as any)[f.key]
    if (f.type === 'list') out[f.key] = Array.isArray(v) ? v.join('\n') : ''
    else if (v === null || v === undefined) out[f.key] = ''
    else out[f.key] = String(v)
  }
  return out
}

function buildPayload(): Record<string, any> {
  const payload: Record<string, any> = {}
  for (const f of modalFields.value) {
    const raw = form[f.key]
    if (f.type === 'list') {
      payload[f.key] = String(raw || '')
        .split('\n')
        .map((x) => x.trim())
        .filter(Boolean)
    } else if (f.type === 'number') {
      payload[f.key] = raw === '' || raw === null || raw === undefined ? null : Number(raw)
    } else {
      payload[f.key] = String(raw ?? '').trim()
    }
  }
  return payload
}

/* ------------------------------------------------------------------ 数据 */

async function loadList() {
  listLoading.value = true
  try {
    const params = new URLSearchParams()
    if (confirmFilter.value) params.set('confirm', confirmFilter.value)
    if (q.value.trim()) params.set('q', q.value.trim())
    const qs = params.toString()
    const res = await api<LedgerListResult>(`/projects/${projectId.value}/ledger/${kind.value}${qs ? `?${qs}` : ''}`)
    items.value = res.items
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    listLoading.value = false
  }
}

async function refreshSummary() {
  try {
    summary.value = await api<LedgerSummary>(`/projects/${projectId.value}/ledger`)
  } catch {
    /* ignore */
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [p, s, cfg, provs] = await Promise.all([
      api<Project>(`/projects/${projectId.value}`),
      api<LedgerSummary>(`/projects/${projectId.value}/ledger`),
      api<RoutesConfig>('/models/routes'),
      api<{ items: Provider[] }>('/models/providers'),
    ])
    project.value = p
    summary.value = s
    routesCfg.value = cfg
    providers.value = provs.items
    await loadList()
  } catch (e) {
    loadError.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

async function confirmItem(it: LedgerEntry) {
  if (busyId.value) return
  busyId.value = it.id
  try {
    const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${kind.value}/${it.id}/confirm`, { method: 'POST' })
    summary.value = res.summary
    flash(`已确认「${ledgerTitle(kind.value, it)}」，会注入后续章节`)
    await loadList()
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    busyId.value = null
  }
}

async function rejectItem(it: LedgerEntry) {
  if (busyId.value) return
  busyId.value = it.id
  try {
    const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${kind.value}/${it.id}/reject`, { method: 'POST' })
    summary.value = res.summary
    flash('已驳回，不会注入后续章节')
    await loadList()
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    busyId.value = null
  }
}

function askRemove(it: LedgerEntry) {
  if (confirmDeleteId.value === it.id) {
    void removeItem(it)
    return
  }
  confirmDeleteId.value = it.id
  if (deleteTimer) window.clearTimeout(deleteTimer)
  deleteTimer = window.setTimeout(() => {
    if (confirmDeleteId.value === it.id) confirmDeleteId.value = null
  }, 3000)
}

async function removeItem(it: LedgerEntry) {
  if (busyId.value) return
  busyId.value = it.id
  confirmDeleteId.value = null
  try {
    const res = await api<LedgerDeleteResult>(`/projects/${projectId.value}/ledger/${kind.value}/${it.id}`, { method: 'DELETE' })
    summary.value = res.summary
    flash('已删除该条目')
    await loadList()
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    busyId.value = null
  }
}

function openCreate() {
  modalKind.value = kind.value
  editingId.value = null
  modalError.value = ''
  Object.keys(form).forEach((k) => delete form[k])
  Object.assign(form, defaultForm(modalKind.value))
  modalOpen.value = true
}

function switchModalKind(k: LedgerKind) {
  if (editingId.value) return
  modalKind.value = k
  Object.keys(form).forEach((key) => delete form[key])
  Object.assign(form, defaultForm(k))
  modalError.value = ''
}

function openEdit(it: LedgerEntry) {
  modalKind.value = kind.value
  editingId.value = it.id
  modalError.value = ''
  Object.keys(form).forEach((k) => delete form[k])
  Object.assign(form, formFromEntry(kind.value, it))
  modalOpen.value = true
}

function closeModal() {
  if (saving.value) return
  modalOpen.value = false
}

async function saveModal() {
  if (saving.value) return
  saving.value = true
  modalError.value = ''
  try {
    const payload = buildPayload()
    if (editingId.value) {
      const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${modalKind.value}/${editingId.value}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      })
      summary.value = res.summary
    } else {
      const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${modalKind.value}`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      summary.value = res.summary
    }
    modalOpen.value = false
    if (kind.value !== modalKind.value) kind.value = modalKind.value
    else await loadList()
    flash('已保存，改动立即生效')
  } catch (e) {
    modalError.value = (e as Error).message
  } finally {
    saving.value = false
  }
}

/* 卡片详情行 */
function detailRows(it: LedgerEntry): { label: string; value: string }[] {
  const rows: { label: string; value: string }[] = []
  if (kind.value === 'characters') {
    const who = [it.role, it.faction].filter(Boolean).join(' · ')
    if (who) rows.push({ label: '身份', value: who })
    if (it.aliases?.length) rows.push({ label: '别名', value: it.aliases.join('、') })
    if (it.immutable_traits?.length) rows.push({ label: '不变特征', value: it.immutable_traits.join('；') })
    if (it.mutable_traits?.length) rows.push({ label: '可变表现', value: it.mutable_traits.join('；') })
    if (it.current_state) rows.push({ label: '当前状态', value: it.current_state })
    if (it.relations?.length) {
      rows.push({
        label: '关系',
        value: it.relations.map((r) => `${r.target}（${r.relation || '关系'}）${r.note ? `：${r.note}` : ''}`).join('；'),
      })
    }
    const chs: string[] = []
    if (it.first_chapter) chs.push(`首次第 ${it.first_chapter} 章`)
    if (it.last_seen_chapter) chs.push(`最近第 ${it.last_seen_chapter} 章`)
    if (chs.length) rows.push({ label: '出场', value: chs.join(' · ') })
    if (it.status && it.status !== 'active') rows.push({ label: '状态', value: CHAR_STATUS_LABEL[it.status] ?? it.status })
  } else if (kind.value === 'facts') {
    const bits: string[] = []
    if (it.chapter) bits.push(`第 ${it.chapter} 章`)
    bits.push(FACT_STATUS_LABEL[it.status || 'active'] ?? '有效')
    rows.push({ label: '来源', value: bits.join(' · ') })
    if (it.tags?.length) rows.push({ label: '标签', value: it.tags.join(' / ') })
    if (it.note) rows.push({ label: '备注', value: it.note })
  } else if (kind.value === 'foreshadows') {
    const bits: string[] = [FORESHADOW_STATUS_LABEL[it.status || 'pending'] ?? '待收']
    if (it.planted_chapter) bits.push(`第 ${it.planted_chapter} 章埋下`)
    if (it.due_chapter) bits.push(`预计第 ${it.due_chapter} 章回收`)
    if (it.payoff_chapter) bits.push(`实际第 ${it.payoff_chapter} 章回收`)
    rows.push({ label: '进度', value: bits.join(' · ') })
    if (it.payoff_direction) rows.push({ label: '回收方向', value: it.payoff_direction })
    if (it.forbidden_reveal) rows.push({ label: '禁泄信息', value: it.forbidden_reveal })
  } else {
    if (it.events?.length) rows.push({ label: '关键事件', value: it.events.map((e, i) => `${i + 1}. ${e}`).join('\n') })
    if (it.character_changes?.length) rows.push({ label: '人物变化', value: it.character_changes.join('\n') })
    if (it.mainline_progress) rows.push({ label: '主线推进', value: it.mainline_progress })
    if (it.foreshadow_handled?.length) rows.push({ label: '伏笔处理', value: it.foreshadow_handled.join('、') })
    if (it.hook) rows.push({ label: '章末钩子', value: it.hook })
    if (it.word_count) rows.push({ label: '定稿字数', value: `${it.word_count} 字` })
  }
  return rows
}

watch(kind, () => {
  confirmFilter.value = ''
  confirmDeleteId.value = null
  void loadList()
})
watch(confirmFilter, () => {
  void loadList()
})
let searchTimer: number | null = null
watch(q, () => {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => void loadList(), 260)
})

onMounted(load)
</script>

<template>
  <div class="lg-page">
    <header class="ws-top">
      <router-link :to="workspaceLink" class="back">← 工作台</router-link>
      <span class="divider"></span>
      <template v-if="project">
        <span class="book-name">{{ project.name }}</span>
        <span class="slash">/</span>
      </template>
      <h1 class="ws-title">记忆库</h1>
      <span class="tag" :class="(summary?.pending_total ?? 0) > 0 ? 'tag-gold' : 'tag-gray'">待确认 {{ summary?.pending_total ?? 0 }}</span>
      <div class="spacer"></div>
      <router-link to="/settings/models" class="model-pill" :title="summaryRoute.ready ? '归纳账本使用的模型（章节摘要任务）' : '章节摘要任务的模型还没配置好'">
        <span class="dot" :class="{ bad: !summaryRoute.ready }"></span>
        <span>摘要模型：{{ summaryRoute.label }}</span>
      </router-link>
    </header>

    <div v-if="loading" class="ws-loading">正在打开记忆库…</div>
    <div v-else-if="loadError" class="ws-error">
      <p>{{ loadError }}</p>
      <router-link :to="workspaceLink" class="btn btn-ghost">返回工作台</router-link>
    </div>

    <div v-else class="lg-body">
      <div class="lg-head">
        <nav class="lg-tabs" aria-label="四本账">
          <button v-for="k in LEDGER_KINDS" :key="k" class="lg-tab" :class="{ active: kind === k }" @click="kind = k">
            <span>{{ LEDGER_LABEL[k] }}</span>
            <span class="num">{{ summary?.counts[k].total ?? 0 }}</span>
            <span v-if="(summary?.counts[k].pending ?? 0) > 0" class="pend">{{ summary?.counts[k].pending }}</span>
          </button>
        </nav>
        <div class="lg-tools">
          <input v-model="q" class="input lg-search" type="search" placeholder="搜索人名、关键词、章号…" aria-label="搜索账本" />
          <div class="lg-chips">
            <button
              v-for="c in filterChips"
              :key="c.value"
              class="lg-chip"
              :class="{ active: confirmFilter === c.value }"
              @click="confirmFilter = c.value"
            >
              {{ c.label }} <span>{{ c.n }}</span>
            </button>
          </div>
          <button class="btn btn-primary btn-sm" @click="openCreate">＋ 手动新增{{ LEDGER_LABEL[kind] }}</button>
        </div>
      </div>

      <p class="lg-hint">
        每章定稿后在章节工作区点「从本章定稿归纳账本」，会列出<strong>待确认</strong>条目；只有<strong>已确认</strong>的条目才会注入后续章节的章框架 / 初稿 / 审查 / 定稿上下文，驳回的不采用。
      </p>

      <div class="lg-list" :class="{ dim: listLoading }">
        <article v-for="it in items" :key="it.id" class="lg-card" :class="it.confirm">
          <div class="lg-card-head">
            <span class="badge" :class="badgeClass(it.confirm)">{{ CONFIRM_LABEL[it.confirm] }}</span>
            <h3 class="lg-card-title">{{ ledgerTitle(kind, it) }}</h3>
            <span class="lg-meta">
              {{ sourceLabel(it) }}
              <template v-if="it.updated_at"> · {{ fmtDateTime(it.updated_at) }}</template>
              <template v-if="it.superseded_by"> · 已被新条目取代</template>
            </span>
          </div>
          <dl v-if="detailRows(it).length" class="lg-rows">
            <template v-for="r in detailRows(it)" :key="r.label">
              <dt>{{ r.label }}</dt>
              <dd>{{ r.value }}</dd>
            </template>
          </dl>
          <div class="lg-card-foot">
            <button v-if="it.confirm === 'pending'" class="btn btn-primary btn-sm" :disabled="busyId === it.id" @click="confirmItem(it)">确认生效</button>
            <button v-if="it.confirm !== 'rejected'" class="btn btn-ghost btn-sm" :disabled="busyId === it.id" @click="rejectItem(it)">驳回</button>
            <button v-if="it.confirm === 'rejected'" class="btn btn-ghost btn-sm" :disabled="busyId === it.id" @click="confirmItem(it)">重新确认</button>
            <button class="btn btn-ghost btn-sm" :disabled="busyId === it.id" @click="openEdit(it)">编辑</button>
            <button class="btn btn-text btn-sm danger" :disabled="busyId === it.id" @click="askRemove(it)">
              {{ confirmDeleteId === it.id ? '再点一次确认删除' : '删除' }}
            </button>
          </div>
        </article>

        <div v-if="!items.length && !listLoading" class="lg-empty">
          <p v-if="q || confirmFilter">没有符合条件的条目，换个关键词或筛选试试。</p>
          <template v-else-if="kind === 'characters'"><p>还没有人物条目。定稿后归纳账本会自动列出新人物与状态变化，也可以点右上角「＋ 手动新增人物」。</p></template>
          <template v-else-if="kind === 'facts'"><p>还没有事实条目。定稿后归纳账本会自动列出「谁 · 做了什么 · 对谁」的关键事实。</p></template>
          <template v-else-if="kind === 'foreshadows'"><p>还没有伏笔条目。定稿后归纳账本会列出新埋下与已回收的伏笔。</p></template>
          <template v-else><p>还没有章节摘要。第 1 章定稿后归纳账本会生成一份结构化摘要，确认后注入后续章节。</p></template>
        </div>
      </div>
    </div>

    <!-- 手动新增 / 编辑弹窗 -->
    <div v-if="modalOpen" class="modal-backdrop" @click.self="closeModal">
      <div class="modal lg-modal" role="dialog" aria-modal="true">
        <button class="modal-close" aria-label="关闭" @click="closeModal">×</button>
        <h2 class="lg-modal-title">{{ modalTitle }}</h2>
        <div v-if="!editingId" class="lg-modal-kinds">
          <button
            v-for="k in LEDGER_KINDS"
            :key="k"
            class="lg-chip"
            :class="{ active: modalKind === k }"
            @click="switchModalKind(k)"
          >
            {{ LEDGER_LABEL[k] }}
          </button>
        </div>
        <div class="lg-form">
          <template v-for="f in modalFields" :key="f.key">
            <label class="field-label" :for="`lg-f-${f.key}`">{{ f.label }}</label>
            <select v-if="f.type === 'select'" :id="`lg-f-${f.key}`" v-model="form[f.key]" class="input">
              <option v-for="o in f.options" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
            <textarea
              v-else-if="f.type === 'textarea' || f.type === 'list'"
              :id="`lg-f-${f.key}`"
              v-model="form[f.key]"
              class="textarea"
              :rows="f.type === 'list' ? 3 : 2"
              :placeholder="f.placeholder || (f.type === 'list' ? '一行一条' : '')"
            ></textarea>
            <input
              v-else
              :id="`lg-f-${f.key}`"
              v-model="form[f.key]"
              class="input"
              :type="f.type === 'number' ? 'number' : 'text'"
              :placeholder="f.placeholder || ''"
            />
            <p v-if="f.hint" class="field-hint">{{ f.hint }}</p>
          </template>
        </div>
        <p v-if="modalError" class="error-text">{{ modalError }}</p>
        <div class="modal-foot">
          <span class="hint">手动新增的条目直接生效；编辑后立即生效，已确认的摘要会同步更新 summary.yaml。</span>
          <button class="btn btn-ghost" :disabled="saving" @click="closeModal">取消</button>
          <button class="btn btn-primary" :disabled="saving" @click="saveModal">{{ saving ? '保存中…' : '保存' }}</button>
        </div>
      </div>
    </div>

    <transition name="fade">
      <div v-if="toast" class="toast" :class="{ bad: toastBad }">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.lg-page {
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
.model-pill {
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
  white-space: nowrap;
}
.model-pill:hover {
  border-color: var(--line-strong);
  color: var(--ink);
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--jade);
  flex: none;
}
.dot.bad {
  background: var(--danger);
}

.lg-body {
  width: min(1040px, 100%);
  margin: 0 auto;
  padding: 22px 26px 80px;
}
.lg-head {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.lg-tabs {
  display: flex;
  gap: 6px;
  border-bottom: 1px solid var(--line);
  padding-bottom: 10px;
  overflow-x: auto;
  scrollbar-width: none;
}
.lg-tabs::-webkit-scrollbar {
  display: none;
}
.lg-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
  border: 1px solid transparent;
  background: transparent;
  border-radius: 999px;
  padding: 6px 14px;
  font-size: 13.5px;
  color: var(--ink-2);
  cursor: pointer;
  font-weight: 600;
}
.lg-tab:hover {
  background: var(--surface-2);
}
.lg-tab.active {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: var(--accent);
}
.lg-tab .num {
  font-size: 12px;
  font-weight: 500;
  color: var(--ink-3);
}
.lg-tab.active .num {
  color: var(--accent);
}
.lg-tab .pend {
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--gold);
  color: #fff;
  font-size: 11px;
  display: inline-grid;
  place-items: center;
}
.lg-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.lg-search {
  width: 240px;
  flex: none;
}
.lg-chips {
  display: flex;
  gap: 6px;
  flex: 1;
  flex-wrap: wrap;
}
.lg-chip {
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 999px;
  padding: 4px 11px;
  font-size: 12px;
  color: var(--ink-2);
  cursor: pointer;
  white-space: nowrap;
}
.lg-chip span {
  color: var(--ink-3);
  margin-left: 3px;
}
.lg-chip:hover {
  border-color: var(--line-strong);
}
.lg-chip.active {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
.lg-chip.active span {
  color: var(--accent);
}
.lg-hint {
  margin: 14px 0 16px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--ink-3);
  background: var(--surface-2);
  border-radius: 8px;
  padding: 9px 12px;
}
.lg-hint strong {
  color: var(--ink-2);
}

.lg-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  transition: opacity 0.15s;
}
.lg-list.dim {
  opacity: 0.55;
}
.lg-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 3px solid var(--line-strong);
  border-radius: 12px;
  padding: 16px 20px 14px;
}
.lg-card.pending {
  border-left-color: var(--gold);
}
.lg-card.confirmed {
  border-left-color: var(--jade);
}
.lg-card.rejected {
  border-left-color: var(--line-strong);
  opacity: 0.75;
}
.lg-card-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 8px;
}
.lg-card-title {
  font-size: 16px;
  font-weight: 700;
  margin: 0;
}
.lg-meta {
  margin-left: auto;
  font-size: 12px;
  color: var(--ink-3);
}
.lg-rows {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr);
  gap: 5px 10px;
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.75;
}
.lg-rows dt {
  color: var(--ink-3);
  font-size: 12.5px;
  padding-top: 2px;
}
.lg-rows dd {
  margin: 0;
  color: var(--ink);
  white-space: pre-line;
  word-break: break-word;
}
.lg-card-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed var(--line);
}
.btn-text.danger {
  color: var(--danger);
}
.lg-empty {
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  padding: 34px 20px;
  text-align: center;
  color: var(--ink-3);
  font-size: 13px;
  line-height: 1.8;
}
.lg-empty p {
  margin: 0;
  max-width: 520px;
  margin-inline: auto;
}

.badge {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.badge-gold {
  background: var(--gold-soft);
  color: var(--gold);
  border: 1px dashed var(--gold);
}
.badge-jade {
  background: var(--jade-soft);
  color: var(--jade);
}
.badge-gray {
  background: var(--surface-2);
  color: var(--ink-2);
}

.lg-modal {
  width: min(640px, 100%);
}
.lg-modal-title {
  font-size: 18px;
  font-weight: 700;
  margin: 0 0 12px;
}
.lg-modal-kinds {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}
.lg-form {
  margin-top: 4px;
}
.lg-form .field-label {
  margin-top: 12px;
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
.toast.bad {
  background: var(--danger);
}

@media (max-width: 760px) {
  .ws-top {
    padding: 10px 14px;
    gap: 8px;
  }
  .book-name,
  .slash,
  .model-pill {
    display: none;
  }
  .lg-body {
    padding: 16px 14px 64px;
  }
  .lg-search {
    width: 100%;
  }
  .lg-meta {
    margin-left: 0;
    width: 100%;
  }
  .lg-card {
    padding: 14px 14px 12px;
  }
}
</style>
