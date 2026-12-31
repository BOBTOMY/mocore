<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  api,
  streamSSE,
  type Artifact,
  type BatchBrief,
  type ChaptersList,
  type LedgerSummary,
  type PipelineInfo,
  type PolishApplied,
  type Project,
  type Provider,
  type RouteRef,
  type RoutesConfig,
  type StageInfo,
} from '../api'
import { downloadFrom } from '../download'
import { STATUS_LABEL, countChars, fmtDate, fmtDateTime, lineMetaOf } from '../meta'
import MdView from '../components/MdView.vue'
import PolishingPanel from '../components/PolishingPanel.vue'
import SelectionToolbar from '../components/SelectionToolbar.vue'
import AutoAdvanceModal from '../components/AutoAdvanceModal.vue'
import { useSelectionPolish } from '../composables/useSelectionPolish'
import { spliceMarkdownBlock } from '../text'

const route = useRoute()
const router = useRouter()
const projectId = computed(() => String(route.params.id))

const loading = ref(true)
const loadError = ref('')
const project = ref<Project | null>(null)
const pipeline = ref<PipelineInfo | null>(null)
const artifacts = reactive<Record<string, Artifact | null>>({})
const chaptersList = ref<ChaptersList | null>(null)
const ledgerSummary = ref<LedgerSummary | null>(null)
const selected = ref('idea')
const expanded = ref(false)

const routesCfg = ref<RoutesConfig | null>(null)
const providers = ref<Provider[]>([])

const toast = ref('')
const toastBad = ref(false)
const confirming = ref(false)
const exporting = ref(false)
const showAuto = ref(false)
const autoBusy = ref(false)

const generatingStage = ref<string | null>(null)
const streamText = ref('')
const thinkingChars = ref(0)
const streamMeta = ref<{ provider_name?: string; model?: string; rev?: number } | null>(null)
const streamError = ref<{ code: string; message: string } | null>(null)
const revision = ref('')
const composerEl = ref<HTMLTextAreaElement | null>(null)
let abortCtrl: AbortController | null = null

/* 手动编辑产物（PUT /stages/{stage}，带 rev 乐观锁） */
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

const stages = computed<StageInfo[]>(() => pipeline.value?.stages ?? [])
const selectedInfo = computed<StageInfo | null>(() => stages.value.find((s) => s.id === selected.value) ?? null)
const selectedArtifact = computed<Artifact | null>(() => artifacts[selected.value] ?? null)

/* 滚动分章（每批 30 章）：批次条、已确认批次预览 */
interface BatchDetail extends BatchBrief {
  content: string
  updated_at?: string | null
}
const batchPreview = ref<BatchDetail | null>(null)
const batchPreviewLoading = ref<number | null>(null)
const rollingMode = computed(() => chaptersList.value?.mode === 'rolling')
const batchHistory = computed<BatchBrief[]>(() => chaptersList.value?.batches ?? [])
const selectedBatch = computed<BatchBrief | null>(() => selectedArtifact.value?.batch ?? selectedInfo.value?.batch ?? null)
const activeBatch = computed<BatchBrief | null>(() => chaptersList.value?.active_batch ?? null)
const nextRange = computed(() => chaptersList.value?.next_range ?? null)

async function previewBatch(no: number) {
  if (batchPreviewLoading.value !== null) return
  batchPreviewLoading.value = no
  try {
    batchPreview.value = await api<BatchDetail>(`/projects/${projectId.value}/chapter-plans/${no}`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    batchPreviewLoading.value = null
  }
}

function batchStatusText(status?: string): string {
  if (status === 'confirmed') return '已确认'
  if (status === 'blocked') return '被拦截'
  if (status === 'awaiting_confirm') return '待确认'
  return status || ''
}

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
} = useSelectionPolish({ contentWrap: contentWrapEl, pendingKey: () => selected.value })
const isStreaming = computed(() => generatingStage.value === selected.value)
const lineMeta = computed(() => lineMetaOf(project.value?.genre_line))
const currentStageName = computed(() => stages.value.find((s) => s.is_current)?.name ?? pipeline.value?.current_stage ?? '')

const selectedIndex = computed(() => stages.value.findIndex((s) => s.id === selected.value))
const nextInfo = computed<StageInfo | null>(() => stages.value[selectedIndex.value + 1] ?? null)

/** 最近一个已开放的前序环节（用来判断前置是否已确认） */
const prevImplemented = computed<StageInfo | null>(() => {
  for (let i = selectedIndex.value - 1; i >= 0; i--) {
    if (stages.value[i].implemented) return stages.value[i]
  }
  return null
})
const prereqOk = computed(() => !prevImplemented.value || prevImplemented.value.status === 'confirmed')

const canStart = computed(() => {
  const info = selectedInfo.value
  if (!info || !info.implemented || generatingStage.value) return false
  if (!prereqOk.value) return false
  if (info.status === 'confirmed') return false
  return !selectedArtifact.value?.exists
})

/** 四类锚点是否已锁定：以后端 pipeline.anchors 为准，旧数据回退到按环节确认状态推断 */
const anchors = computed(() => {
  const a = pipeline.value?.anchors
  const done = (sid: string) => stages.value.find((s) => s.id === sid)?.status === 'confirmed'
  return {
    style: a?.style ?? done('concept'),
    characters: a?.characters ?? done('character_seed'),
    mainline: a?.mainline ?? done('plan_volumes'),
    foreshadow: a?.foreshadow ?? done('plan_volumes'),
  }
})

const selectedRoute = computed(() => routeView(selected.value))

/** 章节工作区入口：优先第一本还没定稿的章，否则回到第一章 */
const firstChapterNo = computed(() => {
  const items = chaptersList.value?.items ?? []
  return (items.find((it) => !it.done) ?? items[0])?.no ?? 1
})
const chapterWorkspaceLink = computed(() => ({ name: 'chapter', params: { id: projectId.value, no: String(firstChapterNo.value) } }))

const STAGE_INTRO: Record<string, string> = {
  idea: '根据你的一句话脑洞，给出题材判断、核心卖点、目标读者、金手指方向与线路建议。生成后停在「待确认」，你确认后才会进入深化。',
  concept: '把构思推进成创作蓝图：故事核四问、红海检测、书名与简介、前三章方向，以及会被锁定的文风锚定卡。必填小节缺一项都会被 G01 拦下。',
  character_seed:
    '把深化稿里的主角与核心配角落成「人物种子」：每个人写清不变特征与可变表现，再定下对手与人物关系张力。确认后锁定为本书的人物基准。',
  plan_volumes:
    '把全书拆成 3–6 卷：分卷总览、每卷目标、卷末高潮、主线方向、伏笔边界，并列出最多 5 行的「卷级期待清单」。必填小节缺一项、期待清单为空或超过 5 行，都会被 G02 拦下。',
  plan_chapters:
    '一次只排接下来 30 章（第 1 批第 1–30 章、第 2 批第 31–60 章…）：写本批目标、逐章分章规划、看点分布与批次交接。确认后这一批才写入章节目录，随后逐章写框架 → 初稿 → 审查 → 定稿；本批全部定稿后再回这里排下一批。章节不连续、标题/看点/钩子缺失或钩子类型不合法会被 G02 拦下。',
}

const CONFIRM_EFFECT: Record<string, string> = {
  concept: '锁定文风锚定卡',
  character_seed: '锁定人物基准',
  plan_volumes: '锁定主线方向与伏笔边界，并写定卷级期待清单',
  plan_chapters: '写入章节目录，开始写这一批',
}

const EDITOR_PLACEHOLDER = '说说你的修改意见，例如：红海检测再具体一点，换个更落地的书名…'
const COMPOSER_PLACEHOLDER: Record<string, string> = {
  idea: '例如：金手指的代价再写清楚一点，目标读者再具体些…',
  concept: '例如：红海检测再具体一点，换个更落地的书名…',
  character_seed: '例如：主角的不变特征再狠一点，再加一个会倒戈的配角…',
  plan_volumes: '例如：第二卷的对手太弱，把卷末高潮写得更具体，期待清单压到 5 行以内…',
  plan_chapters: '例如：第 35 章节奏太快，改成一次小兑现；第 40 章钩子换成危机…',
}

async function exportBook() {
  if (exporting.value) return
  exporting.value = true
  try {
    const name = await downloadFrom(`/api/projects/${projectId.value}/export/txt`, '全书.txt')
    flash(`已导出 ${name}（${project.value?.chapter_count ?? 0} 章已定稿）`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    exporting.value = false
  }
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

function pickFocus(pipe: PipelineInfo): string {
  const impl = pipe.stages.filter((s) => s.implemented)
  const found =
    impl.find((s) => s.status === 'awaiting_confirm') ||
    impl.find((s) => s.status === 'blocked') ||
    impl.find((s) => s.is_current)
  if (found) return found.id
  // 开书五环节都走完后落到章节工作区入口卡片（按章进行）
  const chapterStep = pipe.stages.find((s) => s.scope === 'chapter')
  if (chapterStep) return chapterStep.id
  return impl[impl.length - 1]?.id ?? 'idea'
}

function isChapterStep(s: StageInfo): boolean {
  return s.scope === 'chapter'
}

function stepClass(s: StageInfo): string {
  if (isChapterStep(s)) {
    const ready = !!chaptersList.value?.ready
    if (!ready) return 'future'
    const total = chaptersList.value?.total ?? 0
    const done = chaptersList.value?.finalized ?? 0
    if (total > 0 && done >= total) return 'done'
    return s.id === 'chapter_frame' ? 'current' : 'future'
  }
  if (!s.implemented) return 'future'
  if (generatingStage.value === s.id || s.status === 'generating') return 'generating'
  if (s.status === 'confirmed') return 'done'
  if (s.status === 'awaiting_confirm') return 'awaiting'
  if (s.status === 'blocked' || s.status === 'needs_human') return 'blocked'
  return s.is_current ? 'current' : 'future'
}
function stepMark(s: StageInfo): string {
  const cls = stepClass(s)
  if (cls === 'done') return '✓'
  if (isChapterStep(s)) return '章'
  if (cls === 'blocked') return '!'
  if (cls === 'generating') return '…'
  return String(s.order + 1)
}

function stageIntro(id: string): string {
  return STAGE_INTRO[id] ?? ''
}
function nextHint(id: string): string {
  const idx = stages.value.findIndex((s) => s.id === id)
  const next = stages.value[idx + 1]
  const eff = CONFIRM_EFFECT[id]
  if (!next) return eff ? `确认后${eff}` : ''
  if (id === 'plan_chapters' && rollingMode.value && isChapterStep(next)) {
    return '确认后写入章节目录，进入章节工作区逐章推进；已确认的批次保持不变'
  }
  const nextLabel = next.implemented ? `进入「${next.name}」` : `「${next.name}」将在后续版本开放`
  return eff ? `确认后${eff}，${nextLabel}` : `确认后${nextLabel}`
}

async function loadArtifact(stage: string) {
  try {
    artifacts[stage] = await api<Artifact>(`/projects/${projectId.value}/stages/${stage}`)
  } catch {
    /* 忽略单个环节的读取失败 */
  }
}

/** 一键推进结束后静默刷新：不闪 loading，不打断当前视图之外的滚动位置 */
async function softReload(pick = true) {
  try {
    const [p, pipe, chs, lsum] = await Promise.all([
      api<Project>(`/projects/${projectId.value}`),
      api<PipelineInfo>(`/projects/${projectId.value}/pipeline`),
      api<ChaptersList>(`/projects/${projectId.value}/chapters`),
      api<LedgerSummary>(`/projects/${projectId.value}/ledger`),
    ])
    project.value = p
    pipeline.value = pipe
    chaptersList.value = chs
    ledgerSummary.value = lsum
    await Promise.all(pipe.stages.filter((s) => s.implemented).map((s) => loadArtifact(s.id)))
    if (pick) selected.value = pickFocus(pipe)
  } catch {
    /* 刷新失败时保留当前界面状态，下次手动刷新会恢复 */
  }
}

async function onAutoDone(payload: { reason: string; finalized: number; steps: number }) {
  autoBusy.value = true
  try {
    await softReload(true)
  } finally {
    autoBusy.value = false
  }
  if (payload.reason === 'chapters_done' || payload.reason === 'completed') {
    flash(payload.finalized ? `一键推进完成，本次定稿 ${payload.finalized} 章` : '一键推进完成')
  } else if (payload.reason === 'awaiting_confirm') {
    flash('已生成下一步，确认后才会继续')
  } else if (payload.reason === 'blocked' || payload.reason === 'needs_human') {
    flash('一键推进已暂停：有步骤需要你处理', true)
  }
}

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [p, pipe, cfg, provs, chs, lsum] = await Promise.all([
      api<Project>(`/projects/${projectId.value}`),
      api<PipelineInfo>(`/projects/${projectId.value}/pipeline`),
      api<RoutesConfig>('/models/routes'),
      api<{ items: Provider[] }>('/models/providers'),
      api<ChaptersList>(`/projects/${projectId.value}/chapters`),
      api<LedgerSummary>(`/projects/${projectId.value}/ledger`),
    ])
    project.value = p
    pipeline.value = pipe
    chaptersList.value = chs
    ledgerSummary.value = lsum
    routesCfg.value = cfg
    providers.value = provs.items
    selected.value = pickFocus(pipe)
    await Promise.all(pipe.stages.filter((s) => s.implemented).map((s) => loadArtifact(s.id)))
  } catch (e) {
    loadError.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

function openChapterWorkspace() {
  if (generatingStage.value) {
    flash('正在生成中，请稍候')
    return
  }
  if (!chaptersList.value?.ready) {
    flash('请先确认「章目录」环节，再进入章节工作区')
    return
  }
  router.push(chapterWorkspaceLink.value)
}

function selectStage(s: StageInfo) {
  if (isChapterStep(s)) {
    openChapterWorkspace()
    return
  }
  if (!s.implemented) {
    flash(`「${s.name}」环节将在后续版本开放`)
    return
  }
  if (generatingStage.value) {
    flash('正在生成中，请稍候')
    return
  }
  selected.value = s.id
  expanded.value = false
  revision.value = ''
  streamError.value = null
  cancelEdit()
  resetDirectEditState()
  dismissUndoToast()
}

async function generate(stage: string, action: 'next' | 'revise' | 'next_batch', message = '') {
  if (generatingStage.value) return
  const info = stages.value.find((s) => s.id === stage)
  if (!info?.implemented) return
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
      `/projects/${projectId.value}/stages/${stage}/generate`,
      { action, message },
      (event, data) => {
        if (event === 'meta') streamMeta.value = data
        else if (event === 'thinking') thinkingChars.value = data.chars as number
        else if (event === 'delta') streamText.value += data.text as string
        else if (event === 'error') streamError.value = { code: data.code, message: data.message }
        else if (event === 'done') {
          pipeline.value = data.pipeline as PipelineInfo
          artifacts[stage] = data.artifact as Artifact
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
    try {
      pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
      await loadArtifact(stage)
      project.value = await api<Project>(`/projects/${projectId.value}`)
      chaptersList.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
    } catch {
      /* 刷新失败时保留当前界面状态 */
    }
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
    const res = await api<{ project: Project; pipeline: PipelineInfo; artifact: Artifact }>(
      `/projects/${projectId.value}/stages/${stage}/confirm`,
      { method: 'POST' },
    )
    project.value = res.project
    pipeline.value = res.pipeline
    artifacts[stage] = res.artifact
    try {
      chaptersList.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
    } catch {
      /* ignore */
    }
    selected.value = pickFocus(res.pipeline)
    expanded.value = false
    revision.value = ''
    cancelEdit()
    resetDirectEditState()
    dismissUndoToast()
    flash(`已确认「${res.artifact.title}」，已推进到下一步`)
  } catch (e) {
    flash((e as Error).message, true)
  } finally {
    confirming.value = false
  }
}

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
  await loadArtifact(selected.value)
  try {
    pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
  } catch {
    /* ignore */
  }
  flash('已刷新正文，修改清单已保留，请重新点「应用全部」')
}

async function onPolishApplied(res: PolishApplied) {
  closePolish()
  clearAfterAdopt()
  const stageId = selected.value
  artifacts[stageId] = res.artifact
  try {
    pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
  } catch {
    /* ignore */
  }
  const bad = res.artifact.status === 'blocked'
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

function focusComposer() {
  composerEl.value?.focus()
}

function submitRevision(stage: string) {
  const msg = revision.value.trim()
  if (!msg) return
  generate(stage, 'revise', msg)
}

function composerPlaceholder(id: string): string {
  return COMPOSER_PLACEHOLDER[id] ?? EDITOR_PLACEHOLDER
}

function startEdit() {
  const art = selectedArtifact.value
  if (!art?.content || directEditing.value) return
  resetDirectEditState()
  dismissUndoToast()
  closePolish()
  clearSel()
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
    const updated = await api<Artifact>(`/projects/${projectId.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: newContent, rev: art.rev }),
    })
    artifacts[stage] = updated
    directBlockIndex.value = null
    showUndoToast(stage, before, updated)
    try {
      pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
    } catch {
      /* ignore */
    }
    try {
      chaptersList.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
    } catch {
      /* ignore */
    }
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
  const art = artifacts[u.stage]
  if (!art) {
    dismissUndoToast()
    return
  }
  u.loading = true
  const { stage, before } = u
  try {
    const updated = await api<Artifact>(`/projects/${projectId.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: before, rev: art.rev }),
    })
    artifacts[stage] = updated
    dismissUndoToast()
    if (selected.value === stage) onInlineCancel()
    try {
      pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
    } catch {
      /* ignore */
    }
    try {
      chaptersList.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
    } catch {
      /* ignore */
    }
    flash(`已撤销修改，当前为第 ${updated.rev} 版`)
  } catch (e) {
    u.loading = false
    flash((e as Error).message, true)
    try {
      await loadArtifact(stage)
    } catch {
      /* ignore */
    }
  }
}

async function saveEdit(stage: string) {
  const art = artifacts[stage]
  if (!art || savingEdit.value) return
  if (!editText.value.trim()) {
    flash('内容不能为空', true)
    return
  }
  savingEdit.value = true
  try {
    const updated = await api<Artifact>(`/projects/${projectId.value}/stages/${stage}`, {
      method: 'PUT',
      body: JSON.stringify({ content: editText.value, rev: art.rev }),
    })
    artifacts[stage] = updated
    editing.value = false
    editText.value = ''
    pipeline.value = await api<PipelineInfo>(`/projects/${projectId.value}/pipeline`)
    try {
      chaptersList.value = await api<ChaptersList>(`/projects/${projectId.value}/chapters`)
    } catch {
      /* ignore */
    }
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
    try {
      await loadArtifact(stage)
    } catch {
      /* ignore */
    }
  } finally {
    savingEdit.value = false
  }
}

onMounted(() => {
  load()
})
onBeforeUnmount(() => {
  if (undoToastTimer) window.clearTimeout(undoToastTimer)
})
watch(selected, () => {
  clearSel()
  closePolish()
  resetDirectEditState()
  dismissUndoToast()
})
</script>

<template>
  <div class="ws-page">
    <header class="ws-top">
      <router-link to="/" class="back">← 书架</router-link>
      <span class="divider"></span>
      <template v-if="project">
        <h1 class="ws-title">{{ project.name }}</h1>
        <span class="tag" :class="lineMeta.cls">{{ lineMeta.name }}</span>
      </template>
      <div class="spacer"></div>
      <button
        class="btn btn-primary btn-sm auto-btn"
        :disabled="loading || !project || autoBusy"
        :title="'从当前进度自动往下写：开书五环节 → 逐章推进；可单步或自动确认'"
        @click="showAuto = true"
      >
        ⚡ 一键推进
      </button>
      <router-link :to="{ name: 'snapshots', params: { id: projectId } }" class="btn btn-ghost btn-sm snap-btn">快照</router-link>
      <button
        class="btn btn-ghost btn-sm export-btn"
        :disabled="!project?.chapter_count || exporting"
        :title="project?.chapter_count ? '导出已定稿章节（全书 TXT）' : '有章节定稿后可导出全书 TXT'"
        @click="exportBook"
      >
        {{ exporting ? '导出中…' : '导出全书 TXT' }}
      </button>
      <router-link to="/settings/models" class="model-pill" :title="selectedRoute.ready ? '当前环节使用的模型' : selectedRoute.reason">
        <span class="dot" :class="{ bad: !selectedRoute.ready }"></span>
        <span>模型：{{ selectedRoute.label }}</span>
      </router-link>
    </header>

    <div v-if="loading" class="ws-loading">正在打开作品…</div>

    <div v-else-if="loadError" class="ws-error">
      <p>{{ loadError }}</p>
      <router-link to="/" class="btn btn-ghost">返回书架</router-link>
    </div>

    <template v-else-if="project && pipeline">
      <nav class="stepper" aria-label="环节步进器">
        <button
          v-for="s in stages"
          :key="s.id"
          class="step"
          :class="[stepClass(s), { active: s.id === selected }]"
          :disabled="!s.implemented && !isChapterStep(s)"
          :title="isChapterStep(s) ? `进入章节工作区，按章推进「${s.name}」` : s.implemented ? `查看「${s.name}」` : `${s.name}：后续版本开放`"
          @click="selectStage(s)"
        >
          <span class="step-dot">{{ stepMark(s) }}</span>
          <span class="step-name">{{ s.name }}</span>
        </button>
      </nav>

      <div class="ws-body" :class="{ 'has-panel': polish.open }">
        <!-- 左栏 -->
        <aside class="ws-left">
          <section class="side-block">
            <h3 class="side-title">作品信息</h3>
            <dl class="side-kv">
              <dt>线路</dt>
              <dd><span class="tag" :class="lineMeta.cls">{{ lineMeta.name }}</span></dd>
              <dt>状态</dt>
              <dd>{{ STATUS_LABEL[project.status] ?? project.status }}</dd>
              <dt>当前环节</dt>
              <dd>{{ currentStageName }}</dd>
              <dt>创建于</dt>
              <dd>{{ fmtDate(project.created_at) }}</dd>
              <template v-if="project.imported_from">
                <dt>来源</dt>
                <dd class="imported-src" :title="project.imported_from.filename || ''">
                  TXT 旧稿导入<span v-if="project.imported_from.chapters"> · {{ project.imported_from.chapters }} 章</span>
                </dd>
              </template>
            </dl>
            <div class="idea-box">
              <span class="idea-label">一句话脑洞</span>
              <p>{{ project.idea || '（未填写）' }}</p>
            </div>
            <p v-if="project.imported_from" class="side-note imported-note">
              本书由 <span class="mono">{{ project.imported_from.filename || '旧稿.txt' }}</span> 导入：开书五环节与导入章节已标记为已确认，直接进入章节工作区续写；想加新章，到章节工作区左栏「＋ 新增章节」。
            </p>
          </section>

          <section class="side-block">
            <h3 class="side-title">本书锚点</h3>
            <div class="anchor-row" :class="{ done: anchors.style }">
              <span class="anchor-dot"></span>文风锚定卡<span class="anchor-note">{{ anchors.style ? '已锁定' : '深化确认后锁定' }}</span>
            </div>
            <div class="anchor-row" :class="{ done: anchors.characters }">
              <span class="anchor-dot"></span>人物基准<span class="anchor-note">{{ anchors.characters ? '已锁定' : '人物种子确认后锁定' }}</span>
            </div>
            <div class="anchor-row" :class="{ done: anchors.mainline }">
              <span class="anchor-dot"></span>主线方向<span class="anchor-note">{{ anchors.mainline ? '已锁定' : '分卷架构确认后锁定' }}</span>
            </div>
            <div class="anchor-row" :class="{ done: anchors.foreshadow }">
              <span class="anchor-dot"></span>伏笔边界<span class="anchor-note">{{ anchors.foreshadow ? '已锁定' : '分卷架构确认后锁定' }}</span>
            </div>
          </section>

          <section class="side-block">
            <h3 class="side-title">书稿真源</h3>
            <p class="side-note">
              每确认一步，产物都会以 Markdown 写进作品目录 <span class="mono">stages/</span>；四类锚点分别锁定在
              <span class="mono">anchors/style.md</span>、<span class="mono">characters.md</span>、<span class="mono">mainline.md</span>、<span class="mono">foreshadow.md</span>。
            </p>
          </section>
        </aside>

        <!-- 中栏：产出流 -->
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
                <h2 class="card-title">{{ selectedInfo.name }} · 第 {{ streamMeta?.rev ?? 1 }} 版</h2>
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
                <span class="foot-hint">生成完成后自动保存到作品目录，并可随时停下来写修改意见</span>
              </div>
            </section>

            <!-- 章节四环节：按章进行 -->
            <section v-else-if="isChapterStep(selectedInfo)" class="stage-card start">
              <span class="badge badge-accent">按章进行</span>
              <h2 class="card-title">{{ selectedInfo.name }} · 章节工作区</h2>
              <p class="stage-intro">
                章框架、初稿、审查、定稿这四步按章推进：打开章节工作区选一章，从章框架一路写到定稿。每章确认定稿后，正文会写进
                <span class="mono">chapters/</span> 并计入书稿字数。
              </p>
              <p v-if="chaptersList && chaptersList.total && chaptersList.finalized >= chaptersList.total" class="stage-intro">
                <b>全书 {{ chaptersList.total }} 章已全部定稿 ✓</b> 可以导出全书 TXT，或在章节工作区左栏「＋ 新增章节」加下一章继续写，也可以点顶栏「⚡ 一键推进」。
              </p>
              <p v-else-if="chaptersList && chaptersList.total" class="stage-intro">
                章目录已规划 {{ chaptersList.total }} 章，已定稿 {{ chaptersList.finalized }} 章<template v-if="firstChapterNo"> 下一章从第 {{ firstChapterNo }} 章开始</template>。
              </p>
              <div class="card-foot">
                <router-link v-if="chaptersList?.ready" :to="chapterWorkspaceLink" class="btn btn-primary">进入章节工作区 →</router-link>
                <span v-else class="foot-hint">需要先确认「章目录」环节，才有章节可以写</span>
                <button
                  v-if="chaptersList?.ready"
                  class="btn btn-ghost"
                  :disabled="generatingStage !== null"
                  @click="showAuto = true"
                >
                  ⚡ 一键推进
                </button>
              </div>
            </section>

            <!-- 未开放 -->
            <section v-else-if="!selectedInfo.implemented" class="stage-card placeholder">
              <span class="badge badge-gray">后续版本</span>
              <h2 class="card-title">{{ selectedInfo.name }}</h2>
              <p class="placeholder-desc">
                这个环节将在后续版本开放。当前版本已开放开书五环节：「构思 → 深化构思 → 人物种子 → 分卷架构 → 章目录」，把选题、人物、分卷和章目录定下来。
              </p>
            </section>

            <!-- 已确认但没有产物：导入旧稿时跳过开书环节 -->
            <section v-else-if="selectedInfo.status === 'confirmed' && (!selectedArtifact || !selectedArtifact.exists)" class="stage-card start">
              <span class="badge badge-jade">已确认 ✓</span>
              <h2 class="card-title">{{ selectedInfo.name }} · 已随旧稿导入跳过</h2>
              <p class="stage-intro">
                本书由 TXT 旧稿导入，开书五环节已标记为已确认，不会再重新生成。章节正文与章目录可以在章节工作区查看与续写。
              </p>
              <div class="card-foot">
                <router-link v-if="chaptersList?.ready" :to="chapterWorkspaceLink" class="btn btn-primary">进入章节工作区 →</router-link>
                <span v-else class="foot-hint">本环节无产物文件</span>
              </div>
            </section>

            <!-- 还没开始 -->
            <section v-else-if="!selectedArtifact || !selectedArtifact.exists" class="stage-card start">
              <span class="badge badge-gray">未开始</span>
              <h2 class="card-title">{{ selectedInfo.name }}</h2>
              <p class="stage-intro">{{ stageIntro(selectedInfo.id) }}</p>

              <div v-if="prevImplemented" class="prereq" :class="{ ok: prereqOk }">
                <span class="prereq-dot"></span>
                前置：{{ prereqOk ? `${prevImplemented.name}已确认 ✓` : `需要先确认「${prevImplemented.name}」环节` }}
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
                <button class="btn btn-primary" :disabled="!canStart" @click="generate(selectedInfo.id, 'next')">
                  开始{{ selectedInfo.name }} →
                </button>
                <span v-if="!prereqOk && prevImplemented" class="foot-hint">先回到「{{ prevImplemented.name }}」确认后再来</span>
              </div>
            </section>

            <!-- 已有产物 -->
            <template v-else>
              <div v-if="selectedInfo.status === 'blocked' && selectedArtifact.gate" class="gate-alert hard">
                <div class="ga-title">⛔ {{ selectedArtifact.gate.id }} {{ selectedArtifact.gate.name }}</div>
                <div class="ga-body">{{ selectedArtifact.gate.message }}</div>
                <div class="ga-actions">
                  <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage" @click="generate(selectedInfo.id, 'next')">重新生成</button>
                  <button class="btn btn-ghost btn-sm" :disabled="!!generatingStage || directEditing" @click="startEdit">编辑全文补齐</button>
                  <span class="ga-tip">或点「✎ 直接改」原地改一段，也可以在下面写修改意见让模型补齐</span>
                </div>
              </div>

              <section class="stage-card" :class="selectedInfo.status === 'confirmed' ? 'confirmed' : selectedInfo.status === 'blocked' ? 'blocked' : 'awaiting'">
                <div class="card-head">
                  <span
                    class="badge"
                    :class="selectedInfo.status === 'confirmed' ? 'badge-jade' : selectedInfo.status === 'blocked' ? 'badge-danger' : 'badge-gold'"
                  >
                    {{ selectedInfo.status === 'confirmed' ? '已确认 ✓' : selectedInfo.status === 'blocked' ? '被拦截' : '待确认' }}
                  </span>
                  <h2 class="card-title">{{ selectedArtifact.title }}</h2>
                  <span v-if="selectedInfo.id === 'plan_chapters' && selectedBatch" class="batch-head-badge">
                    第 {{ selectedBatch.no }} 批 · {{ selectedBatch.range_label }}
                  </span>
                  <span class="card-meta">
                    <template v-if="selectedArtifact.model">{{ providerName(selectedArtifact.model.provider) }} · {{ selectedArtifact.model.model }} · </template>
                    {{ selectedArtifact.word_count }} 字 · 第 {{ selectedArtifact.rev }} 版
                    <template v-if="selectedArtifact.updated_at"> · {{ fmtDateTime(selectedArtifact.updated_at) }}</template>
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
                    class="btn btn-ghost btn-sm polish-trigger"
                    :class="{ on: polish.open }"
                    :disabled="!!generatingStage || editing || directEditing"
                    :title="polish.open ? '收起局部打磨面板' : '打开局部打磨面板：讨论 / 改写 / 修改清单'"
                    @click="onTogglePolishPanel"
                  >
                    ✎ 局部打磨<span v-if="pendingCount" class="polish-count">{{ pendingCount }}</span>
                  </button>
                </div>

                <!-- 滚动分章：批次历史 + 排下一批 -->
                <div v-if="selectedInfo.id === 'plan_chapters' && rollingMode" class="batch-strip">
                  <div class="batch-strip-row">
                    <span class="batch-strip-label">分章批次</span>
                    <button
                      v-for="b in batchHistory"
                      :key="b.no"
                      class="batch-chip"
                      :class="[b.status, { active: selectedBatch?.no === b.no }]"
                      :disabled="!!generatingStage || batchPreviewLoading !== null"
                      :title="`预览第 ${b.no} 批（${b.range_label}）存档`"
                      @click="previewBatch(b.no)"
                    >
                      第 {{ b.no }} 批 · {{ b.range_label }}
                      <i>{{ batchStatusText(b.status) }}</i>
                    </button>
                    <span v-if="!batchHistory.length" class="batch-empty">还没有批次：第 1 批将覆盖第 1–30 章</span>
                  </div>
                  <div class="batch-strip-note">
                    <template v-if="activeBatch && activeBatch.status === 'blocked'">
                      第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）被 G02 拦截，请先重新生成或手动编辑补齐；已确认批次的章节不受影响。
                    </template>
                    <template v-else-if="activeBatch">
                      第 {{ activeBatch.no }} 批（{{ activeBatch.range_label }}）待确认：确认前不计入章节目录，已确认批次的章节仍可正常写作；确认或提意见后再排下一批。
                    </template>
                    <template v-else-if="nextRange">
                      <span>已确认 {{ batchHistory.filter((b) => b.status === 'confirmed').length }} 批，章节目录共 {{ chaptersList?.planned_total ?? 0 }} 章。</span>
                      <button
                        class="btn btn-ghost btn-sm"
                        :disabled="!!generatingStage || confirming"
                        :title="`只排第 ${nextRange.start}–${nextRange.end} 章这一批，写完再排下一批`"
                        @click="generate('plan_chapters', 'next_batch')"
                      >
                        ＋ 排下一批（{{ nextRange.range_label }}）
                      </button>
                    </template>
                  </div>
                </div>

                <div v-if="selectedInfo.status === 'confirmed' && selectedArtifact?.gate && !selectedArtifact.gate.ok" class="gate-alert soft inline">
                  <div class="ga-title">⚠ {{ selectedArtifact.gate.id }} {{ selectedArtifact.gate.name }}（仅提示，已保留确认状态）</div>
                  <div class="ga-body">{{ selectedArtifact.gate.message }}</div>
                </div>

                <div v-if="directMode && !editing" class="direct-bar">
                  <span v-if="directEditing">正在编辑段落 · 失焦或 ⌘/Ctrl+Enter 保存，Esc 取消</span>
                  <span v-else>直改模式：点任意段落原地修改，改完自动保存（不调用模型）</span>
                  <button v-if="!directEditing" type="button" class="btn btn-text btn-sm" @click="exitDirectMode">退出</button>
                </div>

                <template v-if="editing">
                  <textarea ref="editTextareaEl" v-model="editText" class="textarea edit-area" rows="18" spellcheck="false" aria-label="编辑环节产物"></textarea>
                  <div class="card-foot">
                    <button class="btn btn-primary btn-sm" :disabled="savingEdit || !editText.trim()" @click="saveEdit(selectedInfo.id)">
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
                      :content="selectedArtifact.content || ''"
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
                  </div>

                  <div v-if="selectedInfo.status === 'awaiting_confirm'" class="card-foot">
                    <button class="btn btn-primary" :disabled="confirming || !!generatingStage || directEditing" @click="confirmStage(selectedInfo.id)">
                      {{ confirming ? '确认中…' : '确认并继续 →' }}
                    </button>
                    <button class="btn btn-ghost" :disabled="!!generatingStage || directEditing" @click="focusComposer">提修改意见</button>
                    <button class="btn btn-text btn-sm edit-link" :disabled="!!generatingStage || directEditing" @click="startEdit">✎ 编辑全文</button>
                    <span class="foot-hint">{{ nextHint(selectedInfo.id) }}</span>
                  </div>
                </template>
              </section>

              <!-- 修改意见输入 -->
              <section v-if="selectedInfo.status !== 'confirmed' && !isStreaming && !editing && !directEditing" class="composer">
                <textarea
                  ref="composerEl"
                  v-model="revision"
                  class="textarea"
                  rows="2"
                  :disabled="!!generatingStage"
                  :placeholder="composerPlaceholder(selectedInfo.id)"
                ></textarea>
                <div class="composer-foot">
                  <span class="composer-hint">
                    {{ revision.trim() ? '会带着上一版产物 + 你的意见，让模型重做本环节' : selectedInfo.status === 'awaiting_confirm' ? '没有意见就点「确认并继续」，产物转正并进入下一步' : '可以重新生成，或写下意见让模型补齐' }}
                  </span>
                  <button v-if="revision.trim()" class="btn btn-primary btn-sm" :disabled="!!generatingStage" @click="submitRevision(selectedInfo.id)">
                    发送修改意见
                  </button>
                  <button v-else-if="selectedInfo.status === 'awaiting_confirm'" class="btn btn-primary btn-sm" :disabled="confirming" @click="confirmStage(selectedInfo.id)">
                    确认并继续 →
                  </button>
                  <button v-else class="btn btn-primary btn-sm" :disabled="!!generatingStage" @click="generate(selectedInfo.id, 'next')">重新生成</button>
                </div>
              </section>

              <!-- 下一步 -->
              <div v-if="selectedInfo.status === 'confirmed' && nextInfo" class="next-note">
                <template v-if="nextInfo.implemented">
                  下一步：
                  <button class="link-btn" @click="selected = nextInfo.id">继续「{{ nextInfo.name }}」→</button>
                </template>
                <template v-else-if="isChapterStep(nextInfo)">
                  <span class="next-dot"></span>「{{ nextInfo.name }}」起按章推进，共 {{ chaptersList?.total ?? 0 }} 章：
                  <router-link v-if="chaptersList?.ready" :to="chapterWorkspaceLink" class="link-btn">进入章节工作区 →</router-link>
                  <span v-else>先确认「章目录」环节。</span>
                </template>
                <template v-else>
                  <span class="next-dot"></span>「{{ nextInfo.name }}」是下一环节，将在后续版本开放。当前版本先到这里，可以回书架继续开新书。
                </template>
              </div>
            </template>
          </template>
        </main>

        <!-- 右栏：记忆库（四本账）；打开局部打磨时让位给停靠面板 -->
        <aside v-if="!polish.open" class="ws-right">
          <div class="mem-head">
            <h3 class="side-title">记忆库</h3>
            <span class="tag" :class="(ledgerSummary?.pending_total ?? 0) > 0 ? 'tag-gold' : 'tag-gray'">待确认 {{ ledgerSummary?.pending_total ?? 0 }}</span>
          </div>
          <div class="mem-tabs">
            <span>人物 {{ ledgerSummary?.counts.characters.total ?? 0 }}</span>
            <span>事实 {{ ledgerSummary?.counts.facts.total ?? 0 }}</span>
            <span>伏笔 {{ ledgerSummary?.counts.foreshadows.total ?? 0 }}</span>
            <span>摘要 {{ ledgerSummary?.counts.summaries.total ?? 0 }}</span>
          </div>
          <div class="mem-empty">
            <p>四本账在每章定稿后从正文归纳，经你确认后注入后续章节的章框架、初稿、审查与定稿；未确认或已驳回的条目不会进入上下文。</p>
            <p class="mem-tip">归纳入口在章节工作区右栏「从本章定稿归纳账本」；这里可以查看和管理全部条目。</p>
          </div>
          <router-link :to="{ name: 'ledger', params: { id: projectId } }" class="btn btn-ghost btn-sm mem-open">打开记忆库 →</router-link>
        </aside>

        <PolishingPanel
          v-if="polish.open && selectedInfo && selectedArtifact"
          v-model:pending="pending"
          class="ws-panel"
          :project-id="projectId"
          target="stage"
          :stage="selectedInfo.id"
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

    <AutoAdvanceModal v-if="showAuto && project" :project="project" @close="showAuto = false" @done="onAutoDone" />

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

    <div v-if="batchPreview" class="batch-modal-mask" @click.self="batchPreview = null">
      <div class="batch-modal" role="dialog" aria-modal="true" :aria-label="`第 ${batchPreview.no} 批分章规划`">
        <div class="batch-modal-head">
          <span class="eyebrow">分章规划存档</span>
          <h3>第 {{ batchPreview.no }} 批 · {{ batchPreview.range_label }}</h3>
          <span class="batch-chip" :class="batchPreview.status">{{ batchStatusText(batchPreview.status) }}</span>
          <span class="batch-modal-meta">{{ batchPreview.word_count ?? 0 }} 字 · 第 {{ batchPreview.rev ?? 1 }} 版</span>
          <button class="modal-close batch-modal-close" aria-label="关闭" @click="batchPreview = null">✕</button>
        </div>
        <div class="batch-modal-body">
          <MdView :content="batchPreview.content || ''" />
        </div>
        <div class="batch-modal-foot">
          <span class="batch-modal-hint">存档只读预览；如需修改，请关闭后在卡片正文里编辑或局部打磨当前批次。</span>
          <button class="btn btn-ghost btn-sm" @click="batchPreview = null">关闭</button>
        </div>
      </div>
    </div>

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
.ws-page {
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
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 40vw;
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
.step:not(:last-child)::after {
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
}
.idea-box {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
}
.idea-label {
  display: block;
  font-size: 11px;
  color: var(--ink-3);
  margin-bottom: 4px;
}
.idea-box p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}
.anchor-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 0;
  font-size: 12.5px;
  color: var(--ink-2);
  border-bottom: 1px dashed var(--line);
}
.anchor-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  border: 1.5px solid var(--line-strong);
  flex: none;
}
.anchor-row.done .anchor-dot {
  background: var(--jade);
  border-color: var(--jade);
}
.anchor-note {
  margin-left: auto;
  font-size: 11px;
  color: var(--ink-3);
}
.anchor-row.done .anchor-note {
  color: var(--jade);
}
.side-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.75;
  color: var(--ink-3);
}
.mono {
  font-family: var(--font-mono);
  font-size: 11.5px;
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

/* 未开始 / 占位 */
.stage-card.start .stage-intro,
.stage-card.placeholder .placeholder-desc {
  margin: 8px 0 4px;
  font-size: 13.5px;
  color: var(--ink-2);
  line-height: 1.8;
  max-width: 640px;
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
}
.ga-actions {
  display: flex;
  align-items: center;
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
.link-btn:hover {
  text-decoration: underline;
}

/* 右栏：记忆库 */
.mem-open {
  display: block;
  text-align: center;
  width: 100%;
  margin-top: 10px;
}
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
.imported-src {
  font-size: 12px;
}
.imported-note {
  margin-top: 10px;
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
  .ws-top {
    padding: 10px 14px;
    gap: 8px;
  }
  /* 手机顶栏放不下全部按钮：收起「导出全书 TXT」（在手机上导出长书不现实），
     避免横向溢出把移动端视口撑宽，导致底部固定的工具条 / 抽屉跑出屏幕 */
  .ws-top .export-btn {
    display: none;
  }
  .ws-title {
    max-width: 34vw;
    font-size: 16px;
  }
  .model-pill {
    max-width: 45vw;
    overflow: hidden;
  }
  .model-pill span:last-child {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .stepper {
    padding: 8px 12px;
  }
  .stage-card {
    padding: 16px 16px 14px;
  }
  .card-meta {
    margin-left: 0;
    width: 100%;
  }
}

/* 滚动分章：批次徽标、批次条与存档预览 */
.batch-head-badge {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid var(--line-strong);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
}
.batch-strip {
  margin: 10px 0 4px;
  padding: 10px 12px;
  border: 1px dashed var(--line-strong);
  border-radius: 10px;
  background: var(--surface-2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.batch-strip-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.batch-strip-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--ink-2);
  margin-right: 2px;
}
.batch-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 9px;
  border-radius: 999px;
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}
.batch-chip:hover:not(:disabled) {
  border-color: var(--line-strong);
  color: var(--ink);
}
.batch-chip:disabled {
  opacity: 0.6;
  cursor: default;
}
.batch-chip i {
  font-style: normal;
  font-size: 11px;
  color: var(--ink-3);
}
.batch-chip.confirmed {
  border-color: rgba(46, 125, 91, 0.35);
  background: rgba(46, 125, 91, 0.08);
}
.batch-chip.confirmed i {
  color: var(--jade);
}
.batch-chip.awaiting_confirm {
  border-color: rgba(190, 140, 40, 0.45);
  background: rgba(190, 140, 40, 0.1);
}
.batch-chip.blocked {
  border-color: rgba(180, 70, 60, 0.45);
  background: rgba(180, 70, 60, 0.08);
}
.batch-chip.active {
  box-shadow: 0 0 0 2px var(--line-strong);
  font-weight: 600;
}
.batch-empty {
  font-size: 12px;
  color: var(--ink-3);
}
.batch-strip-note {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
  color: var(--ink-2);
  line-height: 1.6;
}
.batch-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(24, 20, 16, 0.42);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.batch-modal {
  width: min(860px, 94vw);
  max-height: 86vh;
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: 0 24px 60px rgba(24, 20, 16, 0.25);
  overflow: hidden;
}
.batch-modal-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-2);
}
.batch-modal-head h3 {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
}
.batch-modal-meta {
  font-size: 12px;
  color: var(--ink-3);
}
.batch-modal-close {
  margin-left: auto;
  position: static;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--ink-3);
  font-size: 15px;
  cursor: pointer;
}
.batch-modal-close:hover {
  background: var(--surface);
  color: var(--ink);
}
.batch-modal-body {
  padding: 16px 22px;
  overflow-y: auto;
  flex: 1;
  line-height: 1.75;
}
.batch-modal-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 18px;
  border-top: 1px solid var(--line);
  background: var(--surface-2);
}
.batch-modal-hint {
  flex: 1;
  font-size: 12px;
  color: var(--ink-3);
}
</style>
