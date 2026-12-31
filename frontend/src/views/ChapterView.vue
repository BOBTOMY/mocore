<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  api,
  streamSSE,
  type AddChapterResult,
  type Artifact,
  type ChapterDetail,
  type ChapterLedger,
  type ChapterStageInfo,
  type ChaptersList,
  type GateInfo,
  type ConfirmChapterResult,
  type LedgerEntry,
  type LedgerExtractResult,
  type LedgerKind,
  type LedgerMutationResult,
  type LedgerSummary,
  type PolishApplied,
  type Project,
  type Provider,
  type RouteRef,
  type RoutesConfig,
} from '../api'
import { CONFIRM_LABEL, LEDGER_KINDS, LEDGER_LABEL, ledgerSummaryLine, ledgerTitle } from '../ledger'
import { downloadFrom } from '../download'
import { countChars, fmtDateTime, lineMetaOf } from '../meta'
import MdView from '../components/MdView.vue'
import PolishingPanel from '../components/PolishingPanel.vue'
import SelectionToolbar from '../components/SelectionToolbar.vue'
import TtsPlayer from '../components/TtsPlayer.vue'
import { markdownToPlain, spliceMarkdownBlock } from '../text'
import { useSelectionPolish } from '../composables/useSelectionPolish'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => String(route.params.id))
const chapterNo = computed(() => Number(route.params.no))

const loading = ref(true)
const loadError = ref('')
const project = ref<Project | null>(null)
const detail = ref<ChapterDetail | null>(null)
const chapters = ref<ChaptersList | null>(null)
const chapterLedger = ref<ChapterLedger | null>(null)
const ledgerSummary = ref<LedgerSummary | null>(null)
const extracting = ref(false)
const extractError = ref('')
const ledgerBusy = ref<string | null>(null)
const routesCfg = ref<RoutesConfig | null>(null)
const providers = ref<Provider[]>([])

const selected = ref('chapter_frame')
const expanded = ref(false)

const toast = ref('')
const toastBad = ref(false)
const confirming = ref(false)
const exporting = ref(false)

const generatingStage = ref<string | null>(null)
const streamText = ref('')
const thinkingChars = ref(0)
const streamMeta = ref<{ provider_name?: string; model?: string; rev?: number } | null>(null)
const streamError = ref<{ code: string; message: string } | null>(null)
const revision = ref('')
const composerEl = ref<HTMLTextAreaElement | null>(null)
let abortCtrl: AbortController | null = null

const editing = ref(false)
const editText = ref('')
const savingEdit = ref(false)
const editTextareaEl = ref<HTMLTextAreaElement | null>(null)

/* 正文直接改：段落原位编辑（失焦自动保存 + 6 秒撤销） */
const mdRef = ref<InstanceType<typeof MdView> | null>(null)
const directMode = ref(false)
const directBlockIndex = ref<number | null>(null)
const inlineSaving = ref(false)
const inlineError = ref('')
const directEditing = computed(() => directBlockIndex.value !== null)

interface UndoToast {
  stage: string
  before: string
  message: string
  loading: boolean
}
const undoToast = ref<UndoToast | null>(null)
let undoToastTimer: number | undefined

/* 手动新增章节（M7）：导入旧稿后接着写，或临时加章 */
const showAddChapter = ref(false)
const addTitle = ref('')
const addPoint = ref('')
const addHook = ref('')
const adding = ref(false)
const addErr = ref('')

const stages = computed<ChapterStageInfo[]>(() => detail.value?.stages ?? [])
const selectedInfo = computed<ChapterStageInfo | null>(() => stages.value.find((s) => s.stage === selected.value) ?? null)
const selectedArtifact = computed<ChapterStageInfo | null>(() => (selectedInfo.value?.exists ? selectedInfo.value : null))

/* 语音朗读：走浏览器内置 TTS，不消耗模型额度 */
const ttsOn = ref(false)
const ttsRef = ref<InstanceType<typeof TtsPlayer> | null>(null)
const ttsText = computed(() => markdownToPlain(selectedArtifact.value?.content || ''))

/* 局部打磨：选中正文片段 → 浮动工具条 → 停靠面板（讨论 / 改写 / 修改清单） */
const contentWrapEl = ref<HTMLElement | null>(null)
const {
  selText,
  selPos,
  polish,
  pending,
  pendingCount,
  clearSel,
  openPolish,
  togglePolishPanel,
  closePolish,
  clearAfterAdopt,
  beginToolbarPress,
  endToolbarPress,
} = useSelectionPolish({
  contentWrap: contentWrapEl,
  pendingKey: () => `${chapterNo.value}:${selected.value}`,
  onPanelOpen: () => ttsRef.value?.pause(),
})
const isStreaming = computed(() => generatingStage.value === selected.value)
const lineMeta = computed(() => lineMetaOf(project.value?.genre_line))
const workspaceLink = computed(() => ({ name: 'workspace', params: { id: projectId.value } }))
const ledgerLink = computed(() => ({ name: 'ledger', params: { id: projectId.value } }))
const rollingMode = computed(() => chapters.value?.mode === 'rolling')
const activeBatch = computed(() => chapters.value?.active_batch ?? null)
const nextRange = computed(() => chapters.value?.next_range ?? null)
const finalizeConfirmed = computed(() => stages.value.find((s) => s.stage === 'finalize')?.status === 'confirmed')

/** 本章归纳出的条目（四类混排：待确认在前） */
const ledgerEntries = computed<{ kind: LedgerKind; item: LedgerEntry }[]>(() => {
  const e = chapterLedger.value?.entries
  if (!e) return []
  const prio: Record<string, number> = { pending: 0, confirmed: 1, rejected: 2 }
  const rows: { kind: LedgerKind; item: LedgerEntry }[] = []
  for (const k of LEDGER_KINDS) for (const item of e[k] ?? []) rows.push({ kind: k, item })
  return rows.sort((a, b) => (prio[a.item.confirm] ?? 3) - (prio[b.item.confirm] ?? 3))
})
const chapterPending = computed(() => ledgerEntries.value.filter((r) => r.item.confirm === 'pending').length)

const selectedIndex = computed(() => stages.value.findIndex((s) => s.stage === selected.value))
const prevStage = computed<ChapterStageInfo | null>(() => (selectedIndex.value > 0 ? stages.value[selectedIndex.value - 1] : null))
const nextStage = computed<ChapterStageInfo | null>(() => stages.value[selectedIndex.value + 1] ?? null)

/** 章框架的前置是书级「章目录」确认；其余环节的前置是本章上一环节确认 */
const planConfirmed = computed(() => !!chapters.value?.plan_confirmed)
const prereqOk = computed(() => (selectedIndex.value === 0 ? planConfirmed.value : prevStage.value?.status === 'confirmed'))
const prereqLabel = computed(() => {
  if (selectedIndex.value === 0) {
    return prereqOk.value ? '前置：章目录已确认 ✓' : '需要先确认书稿的「章目录」环节'
  }
  const p = prevStage.value
  return prereqOk.value ? `前置：${p?.name}已确认 ✓` : `需要先确认本章「${p?.name ?? ''}」环节`
})

const canStart = computed(() => {
  const info = selectedInfo.value
  if (!info || generatingStage.value) return false
  if (!prereqOk.value) return false
  if (info.status === 'needs_human') return false
  if (info.status === 'confirmed') return false
  return !info.exists
})

const selectedRoute = computed(() => routeView(selected.value))

const STAGE_INTRO: Record<string, string> = {
  chapter_frame:
    '把本章规划拆成可写的章框架：本章目标、承接上章、场景节拍、冲突与阻碍、转折与兑现、章末钩子、伏笔与回收、出场人物。缺节或不足 300 字会被 G05 拦下，章号对不上规划会被 G04 拦下。',
  draft:
    '按已确认的章框架写本章初稿。会带上四个锚点与上一章结尾，遵守本章的钩子与看点；字数不够本线下限（爽感 1800 / 质感 2500 / 情感 2200）会被 G06 拦下。',
  review:
    '以挑剔的审稿人视角审本章初稿：钩子是否兑现、节奏是否拖、人物是否走形、与锚点是否冲突，并给出可执行的定稿修改建议。审查报告不拦门控，供定稿使用。',
  finalize:
    '带着审查报告修订初稿，产出本章定稿。定稿字数不能少于初稿（G11）；确认定稿后本章完成，并写入书稿目录、计入书稿字数。',
}

const CONFIRM_EFFECT: Record<string, string> = {
  chapter_frame: '本章按此框架开写',
  draft: '初稿写定，进入审查',
  review: '审查意见写定，进入定稿',
  finalize: '本章定稿并计入书稿字数',
}

const COMPOSER_PLACEHOLDER: Record<string, string> = {
  chapter_frame: '例如：第三拍冲突再狠一点，章末钩子换成管事背后有人……',
  draft: '例如：打脸那一段太草率，多写两轮拉扯，字数补到 2000 字以上……',
  review: '例如：再盯一下节奏，前 500 字是不是拖了……',
  finalize: '例如：按审查报告把结尾钩子改得更狠一点……',
}

function flash(msg: string, bad = false) {
  if (msg) dismissUndoToast()
  toast.value = msg
  toastBad.value = bad
  window.setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 2600)
}

function dismissUndoToast() {
  if (undoToastTimer) window.clearTimeout(undoToastTimer)
  undoToastTimer = undefined
  undoToast.value = null
}

function showUndoToast(stage: string, before: string, updated: Artifact) {
  dismissUndoToast()
  const gateWarn = updated.status === 'blocked' || (updated.status === 'confirmed' && !!updated.gate && updated.gate.ok === false)
  undoToast.value = {
    stage,
    before,
    message: gateWarn ? '已保存修改 · 门控有未通过项' : '已保存修改',
    loading: false,
  }
  undoToastTimer = window.setTimeout(() => {
    undoToast.value = null
    undoToastTimer = undefined
  }, 6000)
}

function providerById(id?: string | null): Provider | null {
  return providers.value.find((p) => p.id === id) ?? null
}
function providerName(id?: string | null): string {
  return providerById(id)?.name ?? id ?? ''
}

function refFor(stageId: string): RouteRef | null {
  const cfg = routesCfg.value
  if (!cfg) return null
  if (cfg.mode === 'unified') return cfg.unified
  return cfg.routes[stageId] ?? cfg.unified
}

function routeView(stageId: string): { label: string; ready: boolean; reason: string } {
  const ref = refFor(stageId)
  if (!ref) return { label: '未配置模型', ready: false, reason: '还没有配置模型路由' }
  const prov = providerById(ref.provider)
  const label = prov ? `${prov.name} · ${ref.model}` : `${ref.provider} · ${ref.model}`
  if (!prov) return { label, ready: false, reason: '路由指向的服务商不存在，请到「模型服务」重新选择' }
  if (prov.protocol !== 'ollama' && !prov.has_key) {
    return { label, ready: false, reason: `还没有填写「${prov.name}」的 API Key` }
  }
  if (prov.models.length && !prov.models.some((m) => m.id === ref.model)) {
    return { label, ready: false, reason: `「${prov.name}」下没有模型 ${ref.model}` }
  }
  return { label, ready: true, reason: '' }
}

function pickFocus(d: ChapterDetail): string {
  const st = d.stages
  return (
    st.find((s) => s.status === 'awaiting_confirm') ||
    st.find((s) => s.status === 'blocked' || s.status === 'needs_human') ||
    st.find((s) => s.stage === d.current_stage) ||
    st[st.length - 1]
  )?.stage ?? 'chapter_frame'
}

function stepClass(s: ChapterStageInfo): string {
  if (generatingStage.value === s.stage || s.status === 'generating') return 'generating'
  if (s.status === 'confirmed') return 'done'
  if (s.status === 'awaiting_confirm') return 'awaiting'
  if (s.status === 'blocked' || s.status === 'needs_human') return 'blocked'
  return s.stage === detail.value?.current_stage ? 'current' : 'future'
}
function stepMark(s: ChapterStageInfo): string {
  const cls = stepClass(s)
  if (cls === 'done') return '✓'
  if (cls === 'blocked') return '!'
  if (cls === 'generating') return '…'
  return String(CHAPTER_ORDER.indexOf(s.stage) + 1)
}
const CHAPTER_ORDER = ['chapter_frame', 'draft', 'review', 'finalize']

function nextHint(stage: string): string {
  const eff = CONFIRM_EFFECT[stage]
  const nxt = stages.value.find((s) => s.stage === stage)?.stage
  const idx = stages.value.findIndex((s) => s.stage === nxt)
  const next = stages.value[idx + 1]
  if (!next) return eff ? `确认后${eff}` : ''
  return eff ? `确认后${eff}，进入「${next.name}」` : `确认后进入「${next.name}」`
}

function composerPlaceholder(id: string): string {
  return COMPOSER_PLACEHOLDER[id] ?? '说说你的修改意见…'
}

function fuseMessage(info: ChapterStageInfo): string {
  const msg = info.gate?.message || ''
  return msg || '同一环节连续 3 次未通过门控，已熔断停手等待人工处理。'
}

async function loadChapters() {
  try {
    chapters.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
  } catch {
    /* 侧栏章节列表读不到不影响正文 */
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  resetTransient()
  try {
    const [p, d, chs, cfg, provs, cl, ls] = await Promise.all([
      api<Project>(`/projects/${projectId.value}`),
      api<ChapterDetail>(`/projects/${projectId.value}/chapters/${chapterNo.value}`),
      api<ChaptersList>(`/projects/${projectId.value}/chapters`),
      api<RoutesConfig>('/models/routes'),
      api<{ items: Provider[] }>('/models/providers'),
      api<ChapterLedger>(`/projects/${projectId.value}/chapters/${chapterNo.value}/ledger`),
      api<LedgerSummary>(`/projects/${projectId.value}/ledger`),
    ])
    project.value = p
    detail.value = d
    chapters.value = chs
    routesCfg.value = cfg
    providers.value = provs.items
    chapterLedger.value = cl
    ledgerSummary.value = ls
    selected.value = pickFocus(d)
  } catch (e) {
    loadError.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

function resetTransient() {
  expanded.value = false
  revision.value = ''
  streamError.value = null
  streamMeta.value = null
  streamText.value = ''
  thinkingChars.value = 0
  editing.value = false
  editText.value = ''
  resetDirectEditState()
  dismissUndoToast()
}

function selectStage(s: ChapterStageInfo) {
  if (generatingStage.value) {
    flash('正在生成中，请稍候')
    return
  }
  selected.value = s.stage
  expanded.value = false
  revision.value = ''
  streamError.value = null
  cancelEdit()
  resetDirectEditState()
  dismissUndoToast()
}

function selectChapter(no: number) {
  if (generatingStage.value) {
    flash('正在生成中，请稍候')
    return
  }
  if (no === chapterNo.value) return
  router.push({ name: 'chapter', params: { id: projectId.value, no: String(no) } })
}

function openAddChapter() {
  if (!chapters.value?.plan_confirmed) {
    flash('请先回工作台确认「章目录」环节，再新增章节', true)
    return
  }
  if (generatingStage.value) {
    flash('正在生成中，请稍候')
    return
  }
  addTitle.value = ''
  addPoint.value = ''
  addHook.value = ''
  addErr.value = ''
  showAddChapter.value = true
}

async function submitAddChapter() {
  if (adding.value) return
  const title = addTitle.value.trim()
  if (!title) {
    addErr.value = '请填写章节标题'
    return
  }
  addErr.value = ''
  adding.value = true
  try {
    const res = await api<AddChapterResult>(`/projects/${projectId.value}/chapters`, {
      method: 'POST',
      body: JSON.stringify({ title, point: addPoint.value.trim(), hook: addHook.value.trim() }),
    })
    chapters.value = res.chapters
    showAddChapter.value = false
    flash(`已新增第 ${res.item.no} 章《${res.item.title}》`)
    if (res.item.no !== chapterNo.value) {
      router.push({ name: 'chapter', params: { id: projectId.value, no: String(res.item.no) } })
    }
  } catch (e) {
    addErr.value = (e as Error).message
  } finally {
    adding.value = false
  }
}

async function refreshAll() {
  try {
    const [d, p, cl, ls] = await Promise.all([
      api<ChapterDetail>(`/projects/${projectId.value}/chapters/${chapterNo.value}`),
      api<Project>(`/projects/${projectId.value}`),
      api<ChapterLedger>(`/projects/${projectId.value}/chapters/${chapterNo.value}/ledger`),
      api<LedgerSummary>(`/projects/${projectId.value}/ledger`),
    ])
    detail.value = d
    project.value = p
    chapterLedger.value = cl
    ledgerSummary.value = ls
    await loadChapters()
  } catch {
    /* 刷新失败时保留当前界面状态 */
  }
}

async function generate(stage: string, action: 'next' | 'revise', message = '') {
  if (generatingStage.value) return
  const info = stages.value.find((s) => s.stage === stage)
  if (!info) return
  if (info.status === 'needs_human') {
    flash('本环节已熔断，请手动编辑补齐，或等门控通过后再生成', true)
    return
  }
  generatingStage.value = stage
  selected.value = stage
  streamText.value = ''
  thinkingChars.value = 0
  streamMeta.value = null
  streamError.value = null
  revision.value = ''
  expanded.value = false
  cancelEdit()
  resetDirectEditState()
  dismissUndoToast()
  const ctrl = new AbortController()
  abortCtrl = ctrl
  try {
    await streamSSE(
      `/projects/${projectId.value}/chapters/${chapterNo.value}/stages/${stage}/generate`,
      { action, message },
      (event, data) => {
        if (event === 'meta') streamMeta.value = data
        else if (event === 'thinking') thinkingChars.value = data.chars as number
        else if (event === 'delta') streamText.value += data.text as string
        else if (event === 'error') streamError.value = { code: data.code, message: data.message }
        else if (event === 'done') {
          detail.value = data.chapter as ChapterDetail
          if (typeof data.artifact?.rev === 'number' && streamMeta.value) streamMeta.value.rev = data.artifact.rev
        }
      },
      ctrl.signal,
    )
  } catch (e) {
    const err = e as Error
    if (err.name !== 'AbortError') streamError.value = { code: 'REQUEST_FAILED', message: err.message }
  } finally {
    generatingStage.value = null
    abortCtrl = null
    streamText.value = ''
    await refreshAll()
  }
}

function stop() {
  abortCtrl?.abort()
  flash('已停止生成')
}

async function confirmStage(stage: string) {
  if (confirming.value) return
  confirming.value = true
  try {
    const res = await api<ConfirmChapterResult>(
      `/projects/${projectId.value}/chapters/${chapterNo.value}/stages/${stage}/confirm`,
      { method: 'POST' },
    )
    project.value = res.project
    detail.value = res.chapter
    selected.value = pickFocus(res.chapter)
    expanded.value = false
    revision.value = ''
    cancelEdit()
    resetDirectEditState()
    dismissUndoToast()
    await loadChapters()
    if (res.chapter.current_stage === 'done') flash(`第 ${chapterNo.value} 章已定稿 ✓`)
    else flash(`已确认「${res.artifact.title}」，已推进到下一步`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    confirming.value = false
  }
}

function softNotices(info: ChapterStageInfo): GateInfo[] {
  const g = info.gate
  if (!g) return []
  const list: GateInfo[] = g.notices && g.notices.length ? g.notices : g.soft && !g.ok ? [g] : []
  return list.filter((n) => n && n.ok === false)
}

async function exportChapter(fmt: 'txt' | 'md') {
  if (exporting.value) return
  exporting.value = true
  try {
    const name = await downloadFrom(
      `/api/projects/${projectId.value}/export/chapters/${chapterNo.value}?format=${fmt}`,
      `第${chapterNo.value}章.${fmt}`,
    )
    flash(`已导出 ${name}`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    exporting.value = false
  }
}

function focusComposer() {
  composerEl.value?.focus()
}

function submitRevision(stage: string) {
  const msg = revision.value.trim()
  if (!msg) return
  generate(stage, 'revise', msg)
}

function startEdit() {
  const art = selectedArtifact.value
  if (!art?.content || directEditing.value) return
  resetDirectEditState()
  dismissUndoToast()
  closePolish()
  clearSel()
  ttsOn.value = false
  if (selectedInfo.value?.status === 'confirmed') expanded.value = true
  editText.value = art.content
  editing.value = true
}

function cancelEdit() {
  editing.value = false
  editText.value = ''
}

/* ------------------------------------------------------------ 正文直接改 */

function ensureCanDirectEdit(): boolean {
  if (generatingStage.value || isStreaming.value) {
    flash('正在生成中，请稍候', true)
    return false
  }
  if (pendingCount.value > 0) {
    flash('当前产物还有未应用的 AI 修改清单，请先应用或清空后再直接改', true)
    return false
  }
  return true
}

function resetDirectEditState() {
  directMode.value = false
  directBlockIndex.value = null
  inlineError.value = ''
}

function exitDirectMode() {
  if (directEditing.value || inlineSaving.value) return
  resetDirectEditState()
}

function toggleDirectMode() {
  if (directEditing.value || inlineSaving.value || editing.value) return
  if (directMode.value) {
    exitDirectMode()
    return
  }
  if (!selectedArtifact.value?.content || selectedArtifact.value.error) return
  if (!ensureCanDirectEdit()) return
  if (selectedInfo.value?.status === 'confirmed') expanded.value = true
  directMode.value = true
  inlineError.value = ''
  closePolish()
  clearSel()
  ttsOn.value = false
  dismissUndoToast()
}

function onTogglePolishPanel() {
  if (directEditing.value) return
  resetDirectEditState()
  togglePolishPanel()
}

function onInlineEditIndex(v: number | null) {
  if (v === null) {
    directBlockIndex.value = null
    inlineError.value = ''
    return
  }
  if (directBlockIndex.value !== null) return
  if (!ensureCanDirectEdit()) return
  directBlockIndex.value = v
  inlineError.value = ''
  closePolish()
  clearSel()
  ttsOn.value = false
  dismissUndoToast()
}

function onInlineCancel() {
  directBlockIndex.value = null
  inlineError.value = ''
}

function directEditFromBar() {
  if (!selectedArtifact.value || !selectedInfo.value) return
  if (!ensureCanDirectEdit()) return
  const text = selText.value
  if (!text) return
  if (!directMode.value) {
    if (selectedInfo.value.status === 'confirmed') expanded.value = true
    directMode.value = true
  }
  const started = mdRef.value?.beginDirectEditFromSelection(text) ?? false
  if (started) {
    clearSel()
    return
  }
  // 跨多段 / 标题表格等不可原位编辑：退化为编辑全文，并尽量定位到原选区
  openFullEditAtSelection(text)
}

function openFullEditAtSelection(text: string) {
  clearSel()
  resetDirectEditState()
  closePolish()
  ttsOn.value = false
  dismissUndoToast()
  const art = selectedArtifact.value
  if (!art?.content) return
  if (selectedInfo.value?.status === 'confirmed') expanded.value = true
  editText.value = art.content
  editing.value = true
  nextTick(() => {
    const ta = editTextareaEl.value
    if (!ta) return
    ta.focus()
    const pos = editText.value.indexOf(text)
    if (pos >= 0) {
      ta.setSelectionRange(pos, pos + text.length)
      const beforeLines = editText.value.slice(0, pos).split('\n').length - 1
      ta.scrollTop = Math.max(0, beforeLines * 24 - 80)
    } else {
      ta.setSelectionRange(0, 0)
    }
  })
}

async function onInlineCommit(payload: { startLine: number; endLine: number; text: string }) {
  const art = selectedArtifact.value
  const stage = selected.value
  if (!art?.content || inlineSaving.value) return
  if (generatingStage.value) {
    inlineError.value = '正在生成中，请稍后再保存'
    return
  }
  const before = art.content
  const newContent = spliceMarkdownBlock(before, payload.startLine, payload.endLine, payload.text)
  if (newContent === before) {
    onInlineCancel()
    return
  }
  if (!newContent.trim()) {
    inlineError.value = '正文不能为空'
    return
  }
  inlineSaving.value = true
  inlineError.value = ''
  try {
    const updated = await api<Artifact>(`/projects/${projectId.value}/chapters/${chapterNo.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: newContent, rev: art.rev }),
    })
    directBlockIndex.value = null
    showUndoToast(stage, before, updated)
    await refreshAll()
  } catch (e) {
    // 保存失败保留编辑框内容与旧 rev：网络错误可直接重试，版本冲突可先复制再刷新
    inlineError.value = (e as Error).message || '保存失败，请重试'
  } finally {
    inlineSaving.value = false
  }
}

async function undoLastEdit() {
  const u = undoToast.value
  if (!u || u.loading) return
  const art = selectedArtifact.value
  if (!art || selected.value !== u.stage) {
    dismissUndoToast()
    return
  }
  u.loading = true
  const { stage, before } = u
  try {
    const updated = await api<Artifact>(`/projects/${projectId.value}/chapters/${chapterNo.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: before, rev: art.rev }),
    })
    dismissUndoToast()
    onInlineCancel()
    await refreshAll()
    flash(`已撤销修改，当前为第 ${updated.rev} 版`)
  } catch (e) {
    u.loading = false
    flash((e as Error).message, true)
    await refreshAll()
  }
}

async function saveEdit(stage: string) {
  const art = selectedArtifact.value
  if (!art || savingEdit.value) return
  if (!editText.value.trim()) {
    flash('内容不能为空', true)
    return
  }
  savingEdit.value = true
  try {
    const updated = await api<Artifact>(`/projects/${projectId.value}/chapters/${chapterNo.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: editText.value, rev: art.rev }),
    })
    editing.value = false
    editText.value = ''
    await refreshAll()
    const blocked = updated.status === 'blocked'
    const gateWarn = !!updated.gate && !updated.gate.ok
    flash(
      blocked
        ? '已保存，但门控仍未通过，请继续补齐缺项'
        : gateWarn
          ? '已保存修改（已确认状态保留）；门控有提示，详见卡片'
          : '已保存修改，门控已重新检查',
      blocked,
    )
  } catch (e) {
    flash((e as Error).message, true)
    await refreshAll()
  } finally {
    savingEdit.value = false
  }
}

/* ------------------------------------------------------------ 四本账（记忆库） */

async function refreshChapterLedger() {
  try {
    chapterLedger.value = await api<ChapterLedger>(`/projects/${projectId.value}/chapters/${chapterNo.value}/ledger`)
  } catch {
    /* ignore */
  }
}

async function extractLedger() {
  if (extracting.value) return
  extracting.value = true
  extractError.value = ''
  try {
    const res = await api<LedgerExtractResult>(`/projects/${projectId.value}/chapters/${chapterNo.value}/ledger/extract`, { method: 'POST' })
    chapterLedger.value = res.ledger
    ledgerSummary.value = res.summary
    const total = LEDGER_KINDS.reduce((n, k) => n + (res.created[k] ?? 0), 0)
    flash(total ? `已归纳 ${total} 条待确认条目，确认后才会注入后续章节` : '没有新的待确认条目（已确认或已驳回的不会重复建议）')
  } catch (e) {
    extractError.value = (e as Error).message
  } finally {
    extracting.value = false
  }
}

async function confirmLedger(kind: LedgerKind, item: LedgerEntry) {
  if (ledgerBusy.value) return
  ledgerBusy.value = item.id
  try {
    const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${kind}/${item.id}/confirm`, { method: 'POST' })
    ledgerSummary.value = res.summary
    await refreshChapterLedger()
    flash(`已确认「${ledgerTitle(kind, item)}」，会注入后续章节`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    ledgerBusy.value = null
  }
}

async function rejectLedger(kind: LedgerKind, item: LedgerEntry) {
  if (ledgerBusy.value) return
  ledgerBusy.value = item.id
  try {
    const res = await api<LedgerMutationResult>(`/projects/${projectId.value}/ledger/${kind}/${item.id}/reject`, { method: 'POST' })
    ledgerSummary.value = res.summary
    await refreshChapterLedger()
    flash('已驳回，不会注入后续章节')
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    ledgerBusy.value = null
  }
}

/* ------------------------------------------------------------ 局部打磨 */

function openPolishFromBar(mode: 'discuss' | 'rewrite') {
  if (!selectedArtifact.value) return
  if (directEditing.value) return
  resetDirectEditState()
  const changed = openPolish(mode)
  if (changed) flash('已切换到新选区，上一段的讨论与未采用改写已清空（修改清单不受影响）')
}

function onPolishAdopted() {
  clearAfterAdopt()
  flash(`已加入修改清单（${pending.value.length} 处），可继续选下一段，或在「清单」里一次应用`)
}

async function onPolishRefresh() {
  await refreshAll()
  flash('已刷新正文，修改清单已保留，请重新点「应用全部」')
}

async function onPolishApplied(res: PolishApplied) {
  closePolish()
  clearAfterAdopt()
  await refreshAll()
  const bad = res.artifact.status === 'blocked' || res.artifact.status === 'needs_human'
  flash(
    bad
      ? `已应用 ${res.applied} 处修改，但门控仍未通过，请继续补齐缺项（第 ${res.artifact.rev} 版）`
      : `已应用 ${res.applied} 处修改，更新为第 ${res.artifact.rev} 版（可到「快照」回滚）`,
    bad,
  )
}

function discussModelLabel(): string {
  return routeView('review').label
}

function rewriteModelLabel(): string {
  return routeView('finalize').label
}

/* ------------------------------------------------------------ 语音朗读 */

async function toggleTts() {
  if (ttsOn.value) {
    ttsOn.value = false
    return
  }
  if (!selectedArtifact.value?.content || generatingStage.value || editing.value || directEditing.value) return
  ttsOn.value = true
  await nextTick()
  ttsRef.value?.start()
}

function isBatchStart(idx: number): boolean {
  const items = chapters.value?.items ?? []
  const cur = items[idx]
  if (!cur || !rollingMode.value || !cur.batch_no) return false
  if (idx === 0) return true
  return items[idx - 1]?.batch_no !== cur.batch_no
}
function batchLabel(no?: number): string {
  if (!no) return '手工章节'
  const b = (chapters.value?.batches ?? []).find((x) => x.no === no)
  return b ? `第 ${b.no} 批 · ${b.range_label}` : `第 ${no} 批`
}
function isVolStart(idx: number): boolean {
  const items = chapters.value?.items ?? []
  return idx === 0 || items[idx - 1].volume !== items[idx].volume
}

onMounted(() => {
  load()
})
onBeforeUnmount(() => {
  ttsOn.value = false
  if (undoToastTimer) window.clearTimeout(undoToastTimer)
})
watch(
  () => route.params.no,
  () => {
    if (route.name === 'chapter') {
      clearSel()
      closePolish()
      ttsOn.value = false
      resetDirectEditState()
      dismissUndoToast()
      load()
    }
  },
)
watch(selected, () => {
  clearSel()
  closePolish()
  ttsOn.value = false
  resetDirectEditState()
  dismissUndoToast()
})
</script>

<template>
  <div class="ch-page">
    <header class="ws-top">
      <router-link :to="workspaceLink" class="back">← 工作台</router-link>
      <span class="divider"></span>
      <template v-if="project && detail">
        <span class="book-name">{{ project.name }}</span>
        <span class="slash">/</span>
        <h1 class="ws-title">第 {{ chapterNo }} 章 {{ detail.chapter.title }}</h1>
        <span class="tag" :class="lineMeta.cls">{{ lineMeta.name }}</span>
      </template>
      <div class="spacer"></div>
      <button
        class="btn btn-ghost btn-sm"
        :disabled="!finalizeConfirmed || exporting"
        :title="finalizeConfirmed ? '导出本章定稿（TXT 投稿格式）' : '定稿确认后可导出'"
        @click="exportChapter('txt')"
      >
        {{ exporting ? '导出中…' : '导出本章 TXT' }}
      </button>
      <div class="chapter-nav">
        <button class="btn btn-ghost btn-sm" :disabled="!detail?.prev || !!generatingStage" @click="detail?.prev && selectChapter(detail.prev.no)">
          ‹ 上一章
        </button>
        <button class="btn btn-ghost btn-sm" :disabled="!detail?.next || !!generatingStage" @click="detail?.next && selectChapter(detail.next.no)">
          下一章 ›
        </button>
      </div>
      <router-link to="/settings/models" class="model-pill" :title="selectedRoute.ready ? '当前环节使用的模型' : selectedRoute.reason">
        <span class="dot" :class="{ bad: !selectedRoute.ready }"></span>
        <span>模型：{{ selectedRoute.label }}</span>
      </router-link>
    </header>

    <div v-if="loading" class="ws-loading">正在打开章节…</div>

    <div v-else-if="loadError" class="ws-error">
      <p>{{ loadError }}</p>
      <router-link :to="workspaceLink" class="btn btn-ghost">返回工作台</router-link>
    </div>

    <template v-else-if="project && detail">
      <nav class="stepper" aria-label="章节环节步进器">
        <button
          v-for="s in stages"
          :key="s.stage"
          class="step"
          :class="[stepClass(s), { active: s.stage === selected }]"
          :title="`查看「${s.name}」`"
          @click="selectStage(s)"
        >
          <span class="step-dot">{{ stepMark(s) }}</span>
          <span class="step-name">{{ s.name }}</span>
        </button>
        <span class="step-tail">
          第 {{ chapterNo }} 章 · 定稿 {{ detail.word_count }} 字<template v-if="chapters"> · 全书已定稿 {{ chapters.finalized }}/{{ chapters.total }} 章</template>
        </span>
      </nav>

      <div class="ws-body" :class="{ 'has-panel': polish.open }">
        <!-- 左栏：章节目录 -->
        <aside class="ws-left">
          <section class="side-block">
            <div class="ch-head">
              <h3 class="side-title">章节目录 <span class="side-count">{{ chapters?.total ?? 0 }} 章</span></h3>
              <button
                class="btn btn-text btn-sm ch-add"
                :disabled="!chapters?.plan_confirmed || !!generatingStage"
                :title="chapters?.plan_confirmed ? (rollingMode ? '手工新增一章（只进章节索引）' : '在章目录末尾新增一章') : '先确认「章目录」环节'"
                @click="openAddChapter"
              >
                ＋ 新增章节
              </button>
            </div>
            <div class="ch-list">
              <template v-for="(it, idx) in chapters?.items ?? []" :key="it.no">
                <div v-if="isBatchStart(idx)" class="ch-batch">{{ batchLabel(it.batch_no) }}</div>
                <div v-if="isVolStart(idx)" class="ch-vol">第 {{ it.volume }} 卷</div>
                <button
                  class="ch-item"
                  :class="{ active: it.no === chapterNo, done: it.done, doing: !it.done && it.stage !== 'chapter_frame' }"
                  :disabled="!!generatingStage"
                  @click="selectChapter(it.no)"
                >
                  <span class="ch-dot"></span>
                  <span class="ch-no">{{ it.no }}</span>
                  <span class="ch-name">{{ it.title }}</span>
                </button>
              </template>
              <div v-if="!chapters || !chapters.items.length" class="side-note">
                {{ rollingMode ? '还没有章目录：先去工作台完成第 1 批分章规划（第 1–30 章）。' : '还没有章目录，请先回工作台确认「章目录」。' }}
              </div>
            </div>
            <div
              v-if="rollingMode && (activeBatch || nextRange)"
              class="ch-batch-strip"
              :class="{ warn: activeBatch?.status === 'blocked', wait: activeBatch?.status === 'awaiting_confirm', upcoming: !activeBatch }"
            >
              <template v-if="activeBatch">
                <span v-if="activeBatch.status === 'blocked'">
                  第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）被 G02 拦截，待处理；已规划章节不受影响。
                </span>
                <span v-else>
                  第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）分章规划待确认；已规划章节仍可正常写作。
                </span>
                <router-link :to="workspaceLink" class="link-btn">
                  去工作台{{ activeBatch.status === 'blocked' ? '处理' : '确认' }} →
                </router-link>
              </template>
              <template v-else-if="nextRange">
                <span>已规划到第 {{ chapters?.planned_total ?? chapters?.total ?? 0 }} 章；接下来第 {{ nextRange.start }}–{{ nextRange.end }} 章尚未排期。</span>
                <router-link :to="workspaceLink" class="link-btn">去工作台排下一批 →</router-link>
              </template>
            </div>
          </section>
        </aside>

        <!-- 中栏 -->
        <main class="ws-main">
          <div v-if="streamError && !isStreaming" class="gate-alert hard">
            <div class="ga-title">⛔ 生成失败</div>
            <div class="ga-body">{{ streamError.message }}</div>
            <div class="ga-actions">
              <router-link
                v-if="['NO_API_KEY', 'NO_PROVIDER', 'NO_MODEL', 'NO_ROUTE'].includes(streamError.code)"
                to="/settings/models"
                class="btn btn-ghost btn-sm"
              >
                去配置模型
              </router-link>
            </div>
          </div>

          <template v-if="selectedInfo">
            <!-- 生成中 -->
            <section v-if="isStreaming" class="stage-card generating">
              <div class="card-head">
                <span class="badge badge-accent">生成中</span>
                <h2 class="card-title">{{ selectedInfo.name }} · 第 {{ streamMeta?.rev ?? selectedInfo.rev + 1 }} 版</h2>
                <span v-if="streamMeta" class="card-meta">{{ streamMeta.provider_name }} · {{ streamMeta.model }}</span>
              </div>
              <div class="stream-status">
                <span class="wave"><i></i><i></i><i></i></span>
                <span v-if="!streamText">正在等待模型响应<template v-if="thinkingChars">，已深度思考 {{ thinkingChars }} 字</template>…</span>
                <span v-else>正在输出… {{ countChars(streamText) }} 字</span>
              </div>
              <div v-if="thinkingChars && !streamText" class="think-box">模型正在推理（思考过程不写入书稿），请稍候…</div>
              <div v-if="streamText" class="stream-text"><MdView :content="streamText" /></div>
              <div class="card-foot">
                <button class="btn btn-ghost btn-sm" @click="stop">■ 停止生成</button>
                <span class="foot-hint">生成完成后自动写入章节目录，可随时停下来写修改意见</span>
              </div>
            </section>

            <!-- 已确认但没有产物：TXT 旧稿导入时跳过 -->
            <section v-else-if="selectedInfo.status === 'confirmed' && !selectedArtifact" class="stage-card start">
              <span class="badge badge-jade">已确认 ✓</span>
              <h2 class="card-title">{{ selectedInfo.name }} · 已随旧稿导入跳过</h2>
              <p class="stage-intro">
                第 {{ chapterNo }} 章由 TXT 旧稿导入：章框架、初稿、审查已标记为已确认，不再重新生成。正文在「定稿」里，可以直接查看、导出本章 TXT，或接着写下一章。
              </p>
              <div class="card-foot">
                <button class="btn btn-primary" @click="selected = 'finalize'">查看本章定稿 →</button>
                <span class="foot-hint">想接着写下一章，点左栏「＋ 新增章节」</span>
              </div>
            </section>

            <!-- 还没开始 -->
            <section v-else-if="!selectedArtifact" class="stage-card start">
              <span class="badge badge-gray">未开始</span>
              <h2 class="card-title">{{ selectedInfo.name }}</h2>
              <p class="stage-intro">{{ STAGE_INTRO[selectedInfo.stage] }}</p>

              <div class="prereq" :class="{ ok: prereqOk }">
                <span class="prereq-dot"></span>
                {{ prereqLabel }}
                <router-link v-if="selectedIndex === 0 && !prereqOk" :to="workspaceLink" class="link-btn">回工作台确认章目录 →</router-link>
              </div>

              <div v-if="!selectedRoute.ready" class="gate-alert soft inline">
                <div class="ga-title">模型还没准备好</div>
                <div class="ga-body">{{ selectedRoute.reason }}。填好 Key 后即可开始。</div>
                <div class="ga-actions">
                  <router-link to="/settings/models" class="btn btn-ghost btn-sm">去配置模型</router-link>
                </div>
              </div>
              <div v-else class="start-route">将使用模型：<b>{{ selectedRoute.label }}</b></div>

              <div class="card-foot">
                <button class="btn btn-primary" :disabled="!canStart" @click="generate(selectedInfo.stage, 'next')">
                  开始{{ selectedInfo.name }} →
                </button>
                <span v-if="!prereqOk" class="foot-hint">
                  {{ selectedIndex === 0 ? '先回工作台确认「章目录」再来' : `先确认本章「${prevStage?.name}」再来` }}
                </span>
              </div>
            </section>

            <!-- 已有产物 -->
            <template v-else>
              <!-- 熔断（G08） -->
              <div v-if="selectedInfo.status === 'needs_human'" class="gate-alert hard">
                <div class="ga-title">⛔ G08 熔断 · 同一门控连续 3 次未通过</div>
                <div class="ga-body">{{ fuseMessage(selectedInfo) }}</div>
                <div class="ga-actions">
                  <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage || savingEdit || directEditing" @click="startEdit">编辑全文补齐</button>
                  <span class="ga-tip">补齐后保存（通过门控）即可解除熔断；也可以点「✎ 直接改」原地改一段</span>
                </div>
              </div>

              <!-- 硬拦截 -->
              <div v-else-if="selectedInfo.status === 'blocked' && selectedInfo.gate" class="gate-alert hard">
                <div class="ga-title">⛔ {{ selectedInfo.gate.id }} {{ selectedInfo.gate.name }}</div>
                <div class="ga-body">{{ selectedInfo.gate.message }}</div>
                <div class="ga-actions">
                  <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage" @click="generate(selectedInfo.stage, 'next')">重新生成</button>
                  <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage || directEditing" @click="startEdit">编辑全文补齐</button>
                  <span class="ga-tip">或点「✎ 直接改」原地改一段，也可以在下面写修改意见让模型补齐</span>
                </div>
              </div>

              <!-- 软拦截（G09 钩子重复 / G10 人名一致，可同时出现多条） -->
              <template v-else-if="selectedInfo.status === 'awaiting_confirm' && softNotices(selectedInfo).length">
                <div v-for="n in softNotices(selectedInfo)" :key="n.id" class="gate-alert soft">
                  <div class="ga-title">⚠ {{ n.id }} {{ n.name }}（软提示，不拦确认）</div>
                  <div class="ga-body">{{ n.message }}</div>
                  <div class="ga-actions">
                    <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage" @click="focusComposer">
                      {{ n.id === 'G10' ? '写修改意见改正人名' : '写修改意见换个钩子' }}
                    </button>
                    <span class="ga-tip">
                      {{ n.id === 'G10' ? '也可以直接确认；确认前可到记忆库核对人物，或手动登记新人物' : '也可以直接确认；只要你自己觉得章末钩子没重复就行' }}
                    </span>
                  </div>
                </div>
              </template>

              <section
                class="stage-card"
                :class="
                  selectedInfo.status === 'confirmed'
                    ? 'confirmed'
                    : selectedInfo.status === 'blocked' || selectedInfo.status === 'needs_human'
                      ? 'blocked'
                      : 'awaiting'
                "
              >
                <div class="card-head">
                  <span
                    class="badge"
                    :class="
                      selectedInfo.status === 'confirmed'
                        ? 'badge-jade'
                        : selectedInfo.status === 'blocked' || selectedInfo.status === 'needs_human'
                          ? 'badge-danger'
                          : 'badge-gold'
                    "
                  >
                    {{
                      selectedInfo.status === 'confirmed'
                        ? '已确认 ✓'
                        : selectedInfo.status === 'needs_human'
                          ? '已熔断'
                          : selectedInfo.status === 'blocked'
                            ? '被拦截'
                            : '待确认'
                    }}
                  </span>
                  <h2 class="card-title">{{ selectedInfo.name }} · 第 {{ chapterNo }} 章 {{ detail.chapter.title }}</h2>
                  <span class="card-meta">
                    <template v-if="selectedInfo.model">{{ providerName(selectedInfo.model.provider) }} · {{ selectedInfo.model.model }} · </template>
                    {{ selectedInfo.word_count }} 字 · 第 {{ selectedInfo.rev }} 版
                    <template v-if="selectedInfo.updated_at"> · {{ fmtDateTime(selectedInfo.updated_at) }}</template>
                  </span>
                  <button
                    class="btn btn-ghost btn-sm direct-trigger"
                    :class="{ on: directMode }"
                    :disabled="!!generatingStage || editing || directEditing"
                    :title="directMode ? '退出直接改模式' : '直接改：点任意段落原地编辑，不调用模型'"
                    @click="toggleDirectMode"
                  >
                    {{ directMode ? '✓ 退出直改' : '✎ 直接改' }}
                  </button>
                  <button
                    class="btn btn-ghost btn-sm tts-trigger"
                    :class="{ on: ttsOn }"
                    :disabled="!!generatingStage || editing || directEditing"
                    :title="ttsOn ? '关闭朗读' : '用浏览器语音朗读当前正文（不消耗模型额度）'"
                    @click="toggleTts"
                  >
                    {{ ttsOn ? '🔇 关闭朗读' : '🔊 朗读' }}
                  </button>
                  <button
                    class="btn btn-ghost btn-sm polish-trigger"
                    :class="{ on: polish.open }"
                    :disabled="!!generatingStage || editing || directEditing"
                    :title="polish.open ? '收起局部打磨面板' : '打开局部打磨面板：讨论 / 改写 / 修改清单'"
                    @click="onTogglePolishPanel"
                  >
                    ✎ 局部打磨<span v-if="pendingCount" class="polish-count">{{ pendingCount }}</span>
                  </button>
                </div>

                <div v-if="selectedInfo.status === 'confirmed' && selectedInfo.gate && !selectedInfo.gate.ok" class="gate-alert soft inline">
                  <div class="ga-title">⚠ {{ selectedInfo.gate.id }} {{ selectedInfo.gate.name }}（仅提示，已保留确认状态）</div>
                  <div class="ga-body">{{ selectedInfo.gate.message }}</div>
                </div>

                <div v-if="directMode && !editing" class="direct-bar">
                  <span v-if="directEditing">正在编辑段落 · 失焦或 ⌘/Ctrl+Enter 保存，Esc 取消</span>
                  <span v-else>直改模式：点任意段落原地修改，改完自动保存（不调用模型）</span>
                  <button v-if="!directEditing" type="button" class="btn btn-text btn-sm" @click="exitDirectMode">退出</button>
                </div>

                <template v-if="editing">
                  <textarea ref="editTextareaEl" v-model="editText" class="textarea edit-area" rows="18" spellcheck="false" aria-label="编辑环节产物"></textarea>
                  <div class="card-foot">
                    <button class="btn btn-primary btn-sm" :disabled="savingEdit || !editText.trim()" @click="saveEdit(selectedInfo.stage)">
                      {{ savingEdit ? '保存中…' : '保存修改' }}
                    </button>
                    <button class="btn btn-ghost btn-sm" :disabled="savingEdit" @click="cancelEdit">取消</button>
                    <span class="foot-hint">直接改 Markdown 正文；保存后自动重过门控，版本号 +1</span>
                  </div>
                </template>
                <template v-else>
                  <div
                    ref="contentWrapEl"
                    class="card-content"
                    :class="{ collapsed: selectedInfo.status === 'confirmed' && !expanded }"
                  >
                    <MdView
                      ref="mdRef"
                      :content="selectedInfo.content || ''"
                      :editable="directMode"
                      :edit-index="directBlockIndex"
                      :saving="inlineSaving"
                      :error="inlineError"
                      @update:edit-index="onInlineEditIndex"
                      @commit="onInlineCommit"
                      @cancel="onInlineCancel"
                    />
                  </div>
                  <div v-if="selectedInfo.status === 'confirmed' && !expanded" class="collapse-bar">
                    <button class="btn btn-text btn-sm" @click="expanded = true">展开全文 ↓</button>
                  </div>
                  <div
                    v-if="!directMode && !selText && (selectedInfo.status === 'awaiting_confirm' || (selectedInfo.status === 'confirmed' && expanded))"
                    class="sel-tip"
                  >
                    ✂ 选中正文里的任意一段，可以讨论、局部改写或直接改；直接改不调用模型
                  </div>
                  <div v-if="selectedInfo.status === 'confirmed' && expanded" class="card-foot">
                    <button class="btn btn-text btn-sm" @click="expanded = false">收起 ↑</button>
                    <button class="btn btn-text btn-sm edit-link" :disabled="!!generatingStage || directEditing" @click="startEdit">✎ 编辑全文</button>
                    <template v-if="selectedInfo.stage === 'finalize'">
                      <button class="btn btn-ghost btn-sm" :disabled="exporting" @click="exportChapter('txt')">导出本章 TXT</button>
                      <button class="btn btn-ghost btn-sm" :disabled="exporting" @click="exportChapter('md')">导出本章 MD</button>
                    </template>
                  </div>

                  <div v-if="selectedInfo.status === 'awaiting_confirm'" class="card-foot">
                    <button class="btn btn-primary" :disabled="confirming || !!generatingStage || directEditing" @click="confirmStage(selectedInfo.stage)">
                      {{ confirming ? '确认中…' : '确认并继续 →' }}
                    </button>
                    <button class="btn btn-ghost" :disabled="!!generatingStage || directEditing" @click="focusComposer">提修改意见</button>
                    <button class="btn btn-text btn-sm edit-link" :disabled="!!generatingStage || directEditing" @click="startEdit">✎ 编辑全文</button>
                    <span class="foot-hint">{{ nextHint(selectedInfo.stage) }}</span>
                  </div>
                </template>
              </section>

              <!-- 修改意见输入（熔断时不可再生成） -->
              <section v-if="selectedInfo.status !== 'confirmed' && selectedInfo.status !== 'needs_human' && !isStreaming && !editing && !directEditing" class="composer">
                <textarea
                  ref="composerEl"
                  v-model="revision"
                  class="textarea"
                  rows="2"
                  :disabled="!!generatingStage"
                  :placeholder="composerPlaceholder(selectedInfo.stage)"
                ></textarea>
                <div class="composer-foot">
                  <span class="composer-hint">
                    {{
                      revision.trim()
                        ? '会带着上一版产物 + 你的意见，让模型重做本环节'
                        : selectedInfo.status === 'awaiting_confirm'
                          ? '没有意见就点「确认并继续」，产物转正并进入下一步'
                          : '可以重新生成，或写下意见让模型补齐'
                    }}
                  </span>
                  <button v-if="revision.trim()" class="btn btn-primary btn-sm" :disabled="!!generatingStage" @click="submitRevision(selectedInfo.stage)">
                    发送修改意见
                  </button>
                  <button
                    v-else-if="selectedInfo.status === 'awaiting_confirm'"
                    class="btn btn-primary btn-sm"
                    :disabled="confirming"
                    @click="confirmStage(selectedInfo.stage)"
                  >
                    确认并继续 →
                  </button>
                  <button v-else class="btn btn-primary btn-sm" :disabled="!!generatingStage" @click="generate(selectedInfo.stage, 'next')">重新生成</button>
                </div>
              </section>

              <!-- 下一步 -->
              <div v-if="selectedInfo.status === 'confirmed' && selectedInfo.stage === 'finalize'" class="next-note">
                <template v-if="detail.next">
                  <span class="next-dot"></span>第 {{ chapterNo }} 章已定稿 ✓ 下一章：
                  <button class="link-btn" @click="selectChapter(detail.next!.no)">第 {{ detail.next!.no }} 章《{{ detail.next!.title }}》→</button>
                </template>
                <template v-else-if="rollingMode && activeBatch">
                  <span class="next-dot"></span>当前已规划的章节目录已到最后一章，已定稿 ✓
                  <template v-if="activeBatch.status === 'blocked'">
                    第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）被 G02 拦截，待处理：
                  </template>
                  <template v-else>
                    第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）分章规划待确认：
                  </template>
                  <router-link :to="workspaceLink" class="link-btn">去工作台{{ activeBatch.status === 'blocked' ? '处理' : '确认' }} →</router-link>
                </template>
                <template v-else-if="rollingMode && nextRange">
                  <span class="next-dot"></span>当前已规划的 {{ chapters?.total ?? 0 }} 章已到最后一章，已定稿 ✓ 下一批第 {{ nextRange.start }}–{{ nextRange.end }} 章尚未排期：
                  <router-link :to="workspaceLink" class="link-btn">去工作台排下一批 →</router-link>
                </template>
                <template v-else>
                  <span class="next-dot"></span>这是章目录里的最后一章，已定稿 ✓
                  <router-link :to="workspaceLink" class="link-btn">回工作台 →</router-link>
                </template>
              </div>
              <div v-else-if="selectedInfo.status === 'confirmed' && nextStage" class="next-note">
                下一步：
                <button class="link-btn" @click="selected = nextStage!.stage">继续「{{ nextStage!.name }}」→</button>
              </div>
            </template>
          </template>
          <router-link :to="ledgerLink" class="mem-mobile-link">
            记忆库<template v-if="(ledgerSummary?.pending_total ?? 0) > 0">（待确认 {{ ledgerSummary?.pending_total }}）</template> →
          </router-link>
        </main>

        <!-- 右栏（打开局部打磨时让位给停靠面板） -->
        <aside v-if="!polish.open" class="ws-right">
          <section class="side-block">
            <h3 class="side-title">本章信息</h3>
            <dl class="side-kv">
              <dt>章节</dt>
              <dd>第 {{ chapterNo }} 章 · 第 {{ detail.chapter.volume }} 卷</dd>
              <dt>看点</dt>
              <dd>{{ detail.chapter.point || '（未写）' }}</dd>
              <dt>规划钩子</dt>
              <dd>{{ detail.chapter.hook || '（未写）' }}</dd>
              <dt>上一章</dt>
              <dd>
                <button v-if="detail.prev" class="link-btn small" @click="selectChapter(detail.prev.no)">第 {{ detail.prev.no }} 章 {{ detail.prev.title }}</button>
                <span v-else>（这是第一章）</span>
              </dd>
              <dt>下一章</dt>
              <dd>
                <button v-if="detail.next" class="link-btn small" @click="selectChapter(detail.next.no)">第 {{ detail.next.no }} 章 {{ detail.next.title }}</button>
                <span v-else>（已是最后一章）</span>
              </dd>
            </dl>
          </section>

          <div class="mem-head">
            <h3 class="side-title">记忆库</h3>
            <span class="tag" :class="(ledgerSummary?.pending_total ?? 0) > 0 ? 'tag-gold' : 'tag-gray'">待确认 {{ ledgerSummary?.pending_total ?? 0 }}</span>
          </div>
          <div class="mem-tabs">
            <span v-for="k in LEDGER_KINDS" :key="k">{{ LEDGER_LABEL[k] }} {{ chapterLedger?.counts[k]?.total ?? 0 }}</span>
          </div>

          <div class="mem-action">
            <template v-if="!finalizeConfirmed">
              <p class="mem-tip">本章定稿确认后，可以从定稿正文归纳人物、事实、伏笔与章节摘要，列为待确认；确认后才会注入后续章节。</p>
            </template>
            <template v-else-if="!chapterLedger?.extracted">
              <button class="btn btn-primary btn-sm mem-extract" :disabled="extracting" @click="extractLedger">
                {{ extracting ? '正在归纳账本…' : '从本章定稿归纳账本 →' }}
              </button>
              <p class="mem-tip">用「章节摘要」模型读一遍定稿，列出待确认的人物 / 事实 / 伏笔 / 本章摘要。</p>
            </template>
            <template v-else>
              <div class="mem-done">
                <span class="mem-done-dot"></span>本章已归纳 <span v-if="chapterPending" class="mem-pend-count">· {{ chapterPending }} 条待确认</span>
              </div>
              <button class="link-btn small" :disabled="extracting" @click="extractLedger">{{ extracting ? '正在归纳…' : '重新归纳' }}</button>
            </template>
            <p v-if="extractError" class="mem-error">{{ extractError }}</p>
          </div>

          <div class="mem-list">
            <div v-for="row in ledgerEntries" :key="row.kind + row.item.id" class="mem-item" :class="row.item.confirm">
              <div class="mi-head">
                <span class="mi-kind">{{ LEDGER_LABEL[row.kind] }}</span>
                <span class="mi-title">{{ ledgerTitle(row.kind, row.item) }}</span>
              </div>
              <p v-if="ledgerSummaryLine(row.kind, row.item)" class="mi-line">{{ ledgerSummaryLine(row.kind, row.item) }}</p>
              <div class="mi-foot">
                <span class="mi-state" :class="row.item.confirm">
                  {{ CONFIRM_LABEL[row.item.confirm] }}<template v-if="row.item.superseded_by"> · 已被取代</template>
                </span>
                <template v-if="row.item.confirm === 'pending'">
                  <button class="link-btn small" :disabled="!!ledgerBusy" @click="confirmLedger(row.kind, row.item)">确认</button>
                  <button class="link-btn small muted" :disabled="!!ledgerBusy" @click="rejectLedger(row.kind, row.item)">驳回</button>
                </template>
                <button v-if="row.item.confirm === 'rejected'" class="link-btn small" :disabled="!!ledgerBusy" @click="confirmLedger(row.kind, row.item)">重新确认</button>
              </div>
            </div>
            <p v-if="!ledgerEntries.length && !extracting" class="mem-tip">本章还没有归纳出的条目。</p>
          </div>
          <router-link :to="ledgerLink" class="btn btn-ghost btn-sm mem-open">打开记忆库 →</router-link>
        </aside>

        <PolishingPanel
          v-if="polish.open && selectedInfo && selectedArtifact"
          v-model:pending="pending"
          class="ws-panel"
          :project-id="projectId"
          target="chapter"
          :stage="selectedInfo.stage"
          :chapter-no="chapterNo"
          :stage-name="selectedInfo.name"
          :selected-text="polish.text"
          :base-rev="selectedArtifact.rev"
          :initial-mode="polish.mode"
          :selection-seq="polish.seq"
          :discuss-model="discussModelLabel()"
          :rewrite-model="rewriteModelLabel()"
          @close="closePolish"
          @adopted="onPolishAdopted"
          @applied="onPolishApplied"
          @refresh="onPolishRefresh"
        />
      </div>
    </template>

    <div v-if="showAddChapter" class="modal-backdrop" @click.self="showAddChapter = false">
      <div class="modal add-modal" role="dialog" aria-modal="true" aria-label="新增章节">
        <button class="modal-close" aria-label="关闭" :disabled="adding" @click="showAddChapter = false">✕</button>
        <span class="eyebrow">新增章节</span>
        <h2 class="modal-title">{{ rollingMode ? '手工新增一章' : '在章目录末尾加一章' }}</h2>
        <p v-if="rollingMode" class="modal-sub">
          滚动分章模式下，手工新增的章节只写入章节索引（<span class="mono">chapters.json</span>），不改动当前批次的
          <span class="mono">05-plan-chapters.md</span>；下一批分章规划会自动跳过已占用的章号。新增后同样可以写章框架 → 初稿 → 审查 → 定稿。
        </p>
        <p v-else class="modal-sub">
          新章节会追加到章目录产物（<span class="mono">05-plan-chapters.md</span>）和章节索引里，之后可以写章框架 → 初稿 → 审查 → 定稿。
        </p>
        <form @submit.prevent="submitAddChapter">
          <label class="field-label" for="add-title">章节标题 <span class="opt">最多 60 字，不需要带「第 N 章」前缀</span></label>
          <input id="add-title" v-model="addTitle" class="input" maxlength="60" placeholder="例如：新案上门" :disabled="adding" />
          <label class="field-label" for="add-point">本章看点 <span class="opt">可留空，会写进章目录的「看点」列</span></label>
          <input id="add-point" v-model="addPoint" class="input" maxlength="120" placeholder="例如：旧案卷宗被人重新翻出来" :disabled="adding" />
          <label class="field-label" for="add-hook">章末钩子 <span class="opt">可留空，例如：悬念 / 反转 / 期待</span></label>
          <input id="add-hook" v-model="addHook" class="input" maxlength="120" placeholder="悬念" :disabled="adding" />
          <div v-if="addErr" class="error-text">{{ addErr }}</div>
          <div class="modal-foot">
            <span class="hint">
              {{ rollingMode ? '新增后会自动跳到新章节的章框架页；不会改写当前批次产物。' : '新增后会自动跳到新章节的章框架页；章目录的缺口编号不会被改动。' }}
            </span>
            <button type="button" class="btn btn-ghost" :disabled="adding" @click="showAddChapter = false">取消</button>
            <button type="submit" class="btn btn-primary" :disabled="adding || !addTitle.trim()">
              {{ adding ? '新增中…' : '新增章节 →' }}
            </button>
          </div>
        </form>
      </div>
    </div>

    <TtsPlayer
      v-if="ttsOn && selectedArtifact && selectedInfo"
      ref="ttsRef"
      :text="ttsText"
      :title="`${selectedInfo.name} · 第 ${chapterNo} 章 ${detail?.chapter.title || ''}`"
      @close="ttsOn = false"
    />

    <SelectionToolbar
      v-if="selText && selPos && selectedArtifact && selectedInfo && !editing && !isStreaming && !directEditing"
      :text="selText"
      :pos="selPos"
      @press="beginToolbarPress"
      @release="endToolbarPress"
      @direct="directEditFromBar"
      @discuss="openPolishFromBar('discuss')"
      @rewrite="openPolishFromBar('rewrite')"
      @clear="clearSel"
    />

    <transition name="fade">
      <div v-if="undoToast" class="toast undo-toast" role="status">
        <span>{{ undoToast.message }}</span>
        <button type="button" class="undo-btn" :disabled="undoToast.loading" @click="undoLastEdit">
          {{ undoToast.loading ? '撤销中…' : '撤销' }}
        </button>
      </div>
      <div v-else-if="toast" class="toast" :class="{ bad: toastBad }">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.ch-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.ch-head .side-title {
  margin: 0;
}
.ch-add {
  padding: 2px 6px;
  font-size: 12px;
  white-space: nowrap;
}
.add-modal {
  width: min(560px, 100%);
}
.add-modal .eyebrow {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--accent);
}
.add-modal .modal-title {
  margin-top: 4px;
  font-size: 22px;
  font-weight: 700;
}
.add-modal .modal-sub {
  margin: 4px 0 6px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}
.ch-page {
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
  max-width: 18vw;
  overflow: hidden;
  text-overflow: ellipsis;
}
.slash {
  color: var(--ink-3);
}
.ws-title {
  font-size: 17px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 32vw;
}
.spacer {
  flex: 1;
}
.chapter-nav {
  display: inline-flex;
  gap: 4px;
  flex: none;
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

/* 步进器 */
.stepper {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 10px 26px;
  border-bottom: 1px solid var(--line);
  background: var(--surface);
  overflow-x: auto;
  scrollbar-width: none;
}
.stepper::-webkit-scrollbar {
  display: none;
}
.step {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: none;
  padding: 5px 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
  color: var(--ink-3);
  font-size: 12.5px;
  position: relative;
}
.step:not(:last-of-type)::after {
  content: '';
  width: 18px;
  height: 1px;
  background: var(--line);
  margin-left: 4px;
}
.step:disabled {
  cursor: default;
  opacity: 0.65;
}
.step:not(:disabled):hover {
  background: var(--surface-2);
}
.step-dot {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  border: 1.5px solid var(--line-strong);
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 600;
  color: var(--ink-3);
  background: var(--surface);
  flex: none;
}
.step-name {
  white-space: nowrap;
}
.step.done {
  color: var(--ink-2);
}
.step.done .step-dot {
  background: var(--jade);
  border-color: var(--jade);
  color: #fff;
}
.step.current {
  color: var(--accent);
  font-weight: 600;
}
.step.current .step-dot {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}
.step.awaiting {
  color: var(--gold);
  font-weight: 600;
}
.step.awaiting .step-dot {
  border: 1.5px dashed var(--gold);
  color: var(--gold);
  background: var(--gold-soft);
}
.step.blocked {
  color: var(--danger);
  font-weight: 600;
}
.step.blocked .step-dot {
  border-color: var(--danger);
  color: var(--danger);
  background: var(--danger-soft);
}
.step.generating {
  color: var(--accent);
  font-weight: 600;
}
.step.generating .step-dot {
  border-color: var(--accent);
  border-style: dashed;
  color: var(--accent);
  animation: pulse 1.2s ease-in-out infinite;
}
.step.active {
  background: var(--surface-2);
}
.step-tail {
  margin-left: auto;
  padding-left: 14px;
  font-size: 12px;
  color: var(--ink-3);
  white-space: nowrap;
}
@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.45;
  }
}

/* 三栏（打开局部打磨面板时右侧栏让位给停靠面板） */
.ws-body {
  width: min(1400px, 100%);
  margin: 0 auto;
  padding: 22px 26px 72px;
  display: grid;
  grid-template-columns: 208px minmax(0, 1fr) 300px;
  gap: 22px;
  align-items: start;
}
.ws-body.has-panel {
  grid-template-columns: 208px minmax(0, 1fr) 388px;
}
.ws-panel {
  min-width: 0;
}
.ws-left,
.ws-right {
  position: sticky;
  top: 78px;
}
.side-block {
  margin-bottom: 20px;
}
.side-title {
  font-family: var(--font-sans);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--ink-3);
  margin: 0 0 8px;
}
.side-count {
  margin-left: 6px;
  letter-spacing: 0;
  font-weight: 500;
  color: var(--ink-3);
}
.side-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.75;
  color: var(--ink-3);
}
.side-kv {
  display: grid;
  grid-template-columns: 58px 1fr;
  gap: 6px 8px;
  font-size: 12.5px;
  margin: 0 0 12px;
}
.side-kv dt {
  color: var(--ink-3);
}
.side-kv dd {
  margin: 0;
  color: var(--ink);
  word-break: break-word;
}

/* 章节目录 */
.ch-list {
  max-height: calc(100vh - 160px);
  overflow-y: auto;
  padding-right: 2px;
}
.ch-vol {
  font-size: 11px;
  color: var(--ink-3);
  padding: 8px 4px 4px;
}
.ch-item {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  border: 0;
  background: transparent;
  border-radius: 7px;
  padding: 5px 6px;
  cursor: pointer;
  text-align: left;
  color: var(--ink-2);
  font-size: 12.5px;
}
.ch-item:hover:not(:disabled) {
  background: var(--surface-2);
}
.ch-item:disabled {
  cursor: default;
  opacity: 0.7;
}
.ch-item.active {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.ch-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  border: 1.5px solid var(--line-strong);
  flex: none;
}
.ch-item.done .ch-dot {
  background: var(--jade);
  border-color: var(--jade);
}
.ch-item.doing .ch-dot {
  background: var(--gold);
  border-color: var(--gold);
}
.ch-no {
  width: 20px;
  flex: none;
  text-align: right;
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
  color: var(--ink-3);
}
.ch-item.active .ch-no {
  color: var(--accent);
}
.ch-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 中栏 */
.ws-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.stage-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 3px solid var(--line-strong);
  border-radius: 12px;
  padding: 20px 24px 18px;
  box-shadow: 0 1px 2px rgba(31, 29, 26, 0.03);
}
.stage-card.awaiting {
  border-left-color: var(--accent);
  border-color: var(--accent);
  box-shadow: 0 8px 26px rgba(192, 69, 44, 0.08);
}
.stage-card.confirmed {
  border-left-color: var(--jade);
}
.stage-card.blocked {
  border-left-color: var(--danger);
}
.stage-card.generating {
  border-left-color: var(--accent);
}
.card-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
}
.card-title {
  font-size: 19px;
  font-weight: 700;
}
.card-meta {
  font-size: 12px;
  color: var(--ink-3);
  margin-left: auto;
}
.tts-trigger {
  flex: none;
  margin-left: 2px;
}
.tts-trigger.on {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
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
.badge-danger {
  background: var(--danger-soft);
  color: var(--danger);
}
.badge-accent {
  background: var(--accent-soft);
  color: var(--accent);
}
.badge-gray {
  background: var(--surface-2);
  color: var(--ink-2);
}
.card-content.collapsed {
  max-height: 150px;
  overflow: hidden;
  position: relative;
  mask-image: linear-gradient(180deg, #000 45%, transparent 100%);
  -webkit-mask-image: linear-gradient(180deg, #000 45%, transparent 100%);
}
.collapse-bar {
  display: flex;
  justify-content: center;
  margin-top: 4px;
}
/* 手动编辑区 */
.edit-area {
  margin-top: 6px;
  min-height: 420px;
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.75;
  resize: vertical;
}
.edit-link {
  color: var(--ink-2);
}
.edit-link:hover:not(:disabled) {
  color: var(--accent);
  background: var(--accent-soft);
}
.card-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px dashed var(--line);
}
.foot-hint {
  font-size: 12px;
  color: var(--ink-3);
}

/* 未开始 */
.stage-card.start .stage-intro {
  margin: 8px 0 4px;
  font-size: 13.5px;
  color: var(--ink-2);
  line-height: 1.8;
  max-width: 680px;
}
.prereq {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-top: 10px;
  font-size: 12.5px;
  color: var(--gold);
}
.prereq-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}
.prereq.ok {
  color: var(--jade);
}
.start-route {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--ink-2);
}

/* 门控 / 错误提示 */
.gate-alert {
  border-radius: 10px;
  padding: 14px 18px;
  border-left: 3px solid var(--danger);
  background: var(--danger-soft);
  color: var(--danger);
}
.gate-alert.soft {
  border-left-color: var(--gold);
  background: var(--gold-soft);
  color: #7a5a1f;
}
.gate-alert.inline {
  margin-top: 12px;
  padding: 12px 16px;
}
.gate-alert + .stage-card,
.gate-alert + .gate-alert {
  margin-top: 0;
}
.ga-title {
  font-weight: 700;
  font-size: 14px;
  margin-bottom: 4px;
}
.ga-body {
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-line;
}
.ga-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 10px;
}
.ga-tip {
  font-size: 12px;
  opacity: 0.85;
}

/* 生成中动效 */
.stream-status {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--accent);
  margin-bottom: 10px;
}
.wave {
  display: inline-flex;
  gap: 3px;
  align-items: center;
}
.wave i {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: var(--accent);
  animation: wave 1s ease-in-out infinite;
}
.wave i:nth-child(2) {
  animation-delay: 0.15s;
}
.wave i:nth-child(3) {
  animation-delay: 0.3s;
}
@keyframes wave {
  0%,
  100% {
    opacity: 0.3;
    transform: translateY(0);
  }
  50% {
    opacity: 1;
    transform: translateY(-3px);
  }
}
.think-box {
  font-size: 12.5px;
  color: var(--ink-3);
  background: var(--surface-2);
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 8px;
}
.stream-text {
  margin-top: 6px;
}

/* 修改意见 */
.composer {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px;
}
.composer-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}
.composer-hint {
  flex: 1;
  font-size: 12px;
  color: var(--ink-3);
}

.next-note {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 16px;
  border-radius: 10px;
  background: var(--surface-2);
  font-size: 13px;
  color: var(--ink-2);
}
.next-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--ink-3);
}
.link-btn {
  border: 0;
  background: transparent;
  padding: 0;
  color: var(--accent);
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
}
.link-btn.small {
  font-size: 12.5px;
  font-weight: 500;
  text-align: left;
}
.link-btn:hover {
  text-decoration: underline;
}

/* 记忆库（四本账） */
.mem-action {
  margin-bottom: 12px;
}
.mem-extract {
  width: 100%;
  justify-content: center;
}
.mem-done {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12.5px;
  color: var(--jade);
  font-weight: 600;
  margin-bottom: 2px;
}
.mem-done-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--jade);
}
.mem-pend-count {
  color: var(--gold);
  font-weight: 500;
}
.mem-error {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--danger);
  background: var(--danger-soft);
  border-radius: 6px;
  padding: 6px 8px;
}
.mem-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 10px;
}
.mem-item {
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 3px solid var(--line-strong);
  border-radius: 9px;
  padding: 8px 10px;
}
.mem-item.pending {
  border-left-color: var(--gold);
}
.mem-item.confirmed {
  border-left-color: var(--jade);
}
.mem-item.rejected {
  opacity: 0.6;
}
.mi-head {
  display: flex;
  align-items: baseline;
  gap: 6px;
}
.mi-kind {
  flex: none;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--ink-3);
  background: var(--surface-2);
  border-radius: 4px;
  padding: 1px 5px;
}
.mi-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
  word-break: break-word;
}
.mi-line {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink-2);
  word-break: break-word;
}
.mi-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.mi-state {
  font-size: 11px;
  color: var(--ink-3);
  margin-right: auto;
}
.mi-state.pending {
  color: var(--gold);
  font-weight: 600;
}
.mi-state.confirmed {
  color: var(--jade);
  font-weight: 600;
}
.link-btn.small.muted {
  color: var(--ink-3);
  font-weight: 500;
}
.link-btn:disabled {
  opacity: 0.5;
  cursor: default;
}
.mem-open {
  display: block;
  text-align: center;
  width: 100%;
}
.mem-mobile-link {
  display: none;
}

/* 右栏：记忆库占位 */
.mem-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.mem-head .side-title {
  margin: 0;
}
.mem-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}
.mem-tabs span {
  font-size: 11.5px;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--ink-3);
}
.mem-empty {
  background: var(--surface);
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  padding: 14px;
  font-size: 12.5px;
  color: var(--ink-2);
  line-height: 1.8;
}
.mem-empty p {
  margin: 0 0 8px;
}
.mem-empty .mem-tip {
  margin: 0;
  color: var(--ink-3);
  font-size: 12px;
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
.toast.undo-toast {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  max-width: calc(100vw - 24px);
  border-radius: 12px;
}
.undo-btn {
  border: 1px solid rgba(246, 239, 224, 0.42);
  background: transparent;
  color: #f6efe0;
  border-radius: 6px;
  padding: 3px 10px;
  font-size: 12.5px;
  cursor: pointer;
  white-space: nowrap;
}
.undo-btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.16);
}
.undo-btn:disabled {
  opacity: 0.6;
  cursor: default;
}
.direct-trigger.on {
  border-color: var(--accent);
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 8%, transparent);
}
.direct-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 8px 0 4px;
  padding: 7px 12px;
  border-radius: 8px;
  border: 1px dashed var(--line-strong);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 12.5px;
  line-height: 1.5;
}

@media (max-width: 1279px) {
  .ws-body {
    grid-template-columns: 196px minmax(0, 1fr);
  }
  .ws-right {
    display: none;
  }
  .ws-body.has-panel {
    grid-template-columns: 196px minmax(0, 1fr) 360px;
  }
  .mem-mobile-link {
    display: block;
    text-align: center;
    padding: 11px 14px;
    border-radius: 10px;
    background: var(--surface);
    border: 1px solid var(--line);
    font-size: 13px;
    font-weight: 600;
    color: var(--accent);
  }
}
@media (max-width: 1023px) {
  .ws-body.has-panel {
    grid-template-columns: 196px minmax(0, 1fr);
  }
}
@media (max-width: 900px) {
  .ws-body,
  .ws-body.has-panel {
    grid-template-columns: minmax(0, 1fr);
    padding: 16px 14px 64px;
  }
  .ws-left {
    display: none;
  }
  .book-name,
  .slash {
    display: none;
  }
  .ws-top {
    padding: 10px 14px;
    gap: 8px;
  }
  .ws-title {
    max-width: 34vw;
    font-size: 15px;
  }
  .chapter-nav .btn {
    padding: 4px 6px;
    font-size: 12px;
  }
  .model-pill {
    display: none;
  }
  .stepper {
    padding: 8px 12px;
  }
  .step-tail {
    display: none;
  }
  .stage-card {
    padding: 16px 16px 14px;
  }
  .card-meta {
    margin-left: 0;
    width: 100%;
  }
}

/* 滚动分章：目录批次分隔与提示条 */
.ch-batch {
  margin: 10px 0 4px;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--surface-2);
  border: 1px dashed var(--line-strong);
  font-size: 11.5px;
  font-weight: 700;
  color: var(--ink-2);
  letter-spacing: 0.2px;
}
.ch-batch-strip {
  margin-top: 10px;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  font-size: 12px;
  line-height: 1.65;
  color: var(--ink-2);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ch-batch-strip.wait {
  border-color: rgba(190, 140, 40, 0.45);
  background: rgba(190, 140, 40, 0.08);
}
.ch-batch-strip.warn {
  border-color: rgba(180, 70, 60, 0.45);
  background: rgba(180, 70, 60, 0.07);
}
.ch-batch-strip.upcoming {
  border-style: dashed;
}
</style>
