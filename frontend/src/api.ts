export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export interface User {
  id: number
  username: string
  role: string
}

export interface SetupStatus {
  initialized: boolean
  desktop?: boolean
  app: string
  version: string
  data_dir: string
  books_dir: string
  default_books_dir: string
}

export interface GenreLine {
  id: string
  name: string
  desc: string
}

export interface Meta {
  app: { name: string; version: string }
  genre_lines: GenreLine[]
  stages: string[]
  statuses: string[]
}

export interface Project {
  id: string
  name: string
  idea: string
  genre_line: string
  status: string
  current_stage: string
  stage_index: number
  word_count: number
  chapter_count: number
  created_at: string
  updated_at: string
  imported_from?: ImportedFrom
}

export interface ImportedFrom {
  filename?: string
  encoding?: string
  chapters?: number
  word_count?: number
  imported_at?: string
}

export interface StorageInfo {
  data_dir: string
  books_dir: string
  default_books_dir: string
  writable: boolean
  error: string | null
  disk: { total: number; used: number; free: number }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, {
      credentials: 'same-origin',
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    })
  } catch {
    // 断网 / 服务未启动 / 浏览器离线时给出可读提示，而不是裸的 Failed to fetch
    throw new ApiError(0, '无法连接墨核服务：请检查网络，或确认服务正在运行')
  }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let data: any = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  if (!res.ok) {
    const detail = typeof data?.detail === 'string' ? data.detail : `请求失败（${res.status}）`
    throw new ApiError(res.status, detail)
  }
  return data as T
}

/* ---------------------------------------------------------------- M1 类型 */

export interface ModelInfo {
  id: string
  label: string
  context_window: number
  max_output: number
  supports_structured: boolean
  reasoning: string | null
}

export interface Provider {
  id: string
  name: string
  protocol: 'openai' | 'anthropic' | 'ollama' | string
  protocol_label: string
  kind: 'cloud' | 'local' | string
  base_url: string
  thinking_mode?: string | null
  default: boolean
  has_key: boolean
  key_masked: string | null
  models: ModelInfo[]
  discovered?: string[]
}

export interface ProviderTemplate {
  key: string
  name: string
  protocol: string
  base_url: string
  thinking_mode?: string | null
  models: ModelInfo[]
}

export interface TaskDef {
  id: string
  label: string
  desc: string
}

export interface RouteRef {
  provider: string
  model: string
  /** DeepSeek 思考模式：off = 非思考，high / max = 思考开启 + 强度（缺省按默认：思考·高） */
  thinking?: string
  /** 旧版字段（仅兼容读取） */
  reasoning?: string
}

export interface RoutesConfig {
  mode: 'fine' | 'unified'
  routes: Record<string, RouteRef>
  unified: RouteRef
  tasks: TaskDef[]
}

export interface GateInfo {
  id: string
  name: string
  ok: boolean
  missing: string[]
  message: string
  soft?: boolean
  fail_count?: number
  fused?: boolean
  notices?: GateInfo[]
}

export interface BatchBrief {
  no: number
  start: number
  end: number
  range_label: string
  status?: string
  rev?: number
  file?: string | null
  model?: { provider: string; model: string } | null
  word_count?: number
  created_at?: string | null
  confirmed_at?: string | null
}

export interface BatchRange {
  batch_no: number
  start: number
  end: number
  range_label: string
  pending: boolean
}

export interface StageInfo {
  id: string
  name: string
  order: number
  scope: string
  implemented: boolean
  status: string
  rev: number | null
  model: { provider: string; model: string } | null
  updated_at: string | null
  confirmed_at: string | null
  gate: GateInfo | null
  error: string | null
  has_artifact: boolean
  is_current: boolean
  batch?: BatchBrief | null
}

export interface AnchorState {
  style: boolean
  characters: boolean
  mainline: boolean
  foreshadow: boolean
}

export interface PipelineInfo {
  project_id: string
  current_stage: string
  stages: StageInfo[]
  anchors?: AnchorState
}

export interface Artifact {
  stage: string
  title: string
  exists: boolean
  status: string
  content: string | null
  word_count: number
  rev: number
  model: { provider: string; model: string } | null
  updated_at: string | null
  gate: GateInfo | null
  error?: string | null
  batch?: BatchBrief | null
}

export interface TestResult {
  ok: boolean
  latency_ms: number
  message: string
  models: string[]
  provider_id?: string
}

/* ------------------------------------------------------------- SSE 流式 */

export async function streamSSE(
  path: string,
  body: unknown,
  onEvent: (event: string, data: any) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`/api${path}`, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(body ?? {}),
    signal,
  })
  if (!res.ok) {
    let detail = `请求失败（${res.status}）`
    try {
      const data = await res.json()
      if (typeof data?.detail === 'string') detail = data.detail
    } catch {
      /* ignore */
    }
    throw new ApiError(res.status, detail)
  }
  if (!res.body) throw new ApiError(500, '当前浏览器不支持流式响应')
  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let idx = buffer.indexOf('\n\n')
    while (idx !== -1) {
      const raw = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      let event = 'message'
      const dataLines: string[] = []
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      }
      if (dataLines.length) {
        try {
          onEvent(event, JSON.parse(dataLines.join('\n')))
        } catch {
          /* 忽略格式不对的片段 */
        }
      }
      idx = buffer.indexOf('\n\n')
    }
  }
}

/* ---------------------------------------------------------------- M3 章节 */

export interface ChapterStageInfo {
  id: string
  name: string
  stage: string
  title: string
  exists: boolean
  status: string
  content: string | null
  word_count: number
  rev: number
  model: { provider: string; model: string } | null
  updated_at: string | null
  confirmed_at: string | null
  gate: (GateInfo & { soft?: boolean; fail_count?: number; fused?: boolean }) | null
  error: string | null
}

export interface ChapterItem {
  no: number
  title: string
  volume: number
  point: string
  hook: string
  statuses: Record<string, string>
  stage: string
  done: boolean
  has_frame: boolean
  word_count: number
  final_word_count: number
  batch_no?: number
  source?: string
}

export interface ChaptersList {
  ready: boolean
  plan_confirmed: boolean
  total: number
  finalized: number
  current_stage: string
  items: ChapterItem[]
  mode?: 'rolling' | 'legacy'
  batches?: BatchBrief[]
  active_batch?: BatchBrief | null
  next_range?: BatchRange | null
  planned_total?: number
}

export interface ChapterDetail {
  chapter: { no: number; title: string; volume: number; point: string; hook: string }
  stages: ChapterStageInfo[]
  current_stage: string
  word_count: number
  prev: { no: number; title: string } | null
  next: { no: number; title: string } | null
}

export interface ConfirmChapterResult {
  project: Project
  chapter: ChapterDetail
  artifact: Artifact
}

/* ---------------------------------------------------------------- M4 四本账 */

export type LedgerKind = 'characters' | 'facts' | 'foreshadows' | 'summaries'
export type LedgerConfirm = 'pending' | 'confirmed' | 'rejected'

export interface LedgerRelation {
  target: string
  relation: string
  note?: string
}

export interface LedgerEntry {
  id: string
  confirm: LedgerConfirm
  origin?: 'extract' | 'manual' | string
  source_chapter?: number | null
  created_at?: string
  updated_at?: string
  confirmed_at?: string | null
  supersedes?: string | null
  superseded_by?: string | null
  effective?: boolean
  // 人物
  name?: string
  aliases?: string[]
  role?: string
  faction?: string
  immutable_traits?: string[]
  mutable_traits?: string[]
  current_state?: string
  relations?: LedgerRelation[]
  first_chapter?: number | null
  last_seen_chapter?: number | null
  status?: string
  // 事实
  subject?: string
  predicate?: string
  object?: string
  chapter?: number | null
  tags?: string[]
  note?: string
  // 伏笔
  planted_chapter?: number | null
  due_chapter?: number | null
  payoff_direction?: string
  forbidden_reveal?: string
  payoff_chapter?: number | null
  // 摘要
  title?: string
  events?: string[]
  character_changes?: string[]
  mainline_progress?: string
  foreshadow_handled?: string[]
  hook?: string
  word_count?: number
}

export interface LedgerKindCount {
  total: number
  pending: number
  confirmed: number
  rejected: number
}

export type LedgerCounts = Record<LedgerKind, LedgerKindCount>

export interface LedgerSummary {
  counts: LedgerCounts
  pending_total: number
}

export interface LedgerListResult {
  kind: LedgerKind
  label: string
  items: LedgerEntry[]
  counts: LedgerKindCount
  pending_total: number
}

export interface LedgerMutationResult {
  item: LedgerEntry
  summary: LedgerSummary
}

export interface LedgerDeleteResult {
  deleted: string
  summary: LedgerSummary
}

export interface ChapterLedger {
  counts: LedgerCounts
  pending_total: number
  extracted: boolean
  entries: Record<LedgerKind, LedgerEntry[]>
}

export interface LedgerExtractResult {
  created: Record<LedgerKind, number>
  ledger: ChapterLedger
  summary: LedgerSummary
}

/* ------------------------------------------------------------ 规则包（M6） */
export interface RuleInfo {
  name: string
  stage: string
  stage_label: string
  line: string
  line_label: string
  title: string
  edited: boolean
  size: number
  updated_at: string | null
}

export interface RuleListResult {
  items: RuleInfo[]
  custom_dir: string
  edited_count: number
  stage_labels: Record<string, string>
}

export interface RuleDetail extends RuleInfo {
  content: string
  builtin_content: string
  builtin_title: string
  max_chars: number
}

/* ------------------------------------------------------------ 快照备份（M6） */
export interface SnapshotInfo {
  id: string
  file: string
  created_at: string
  note: string
  size: number
  files: number
  chapter_count: number
  word_count: number
  exists?: boolean
}

export interface SnapshotListResult {
  items: SnapshotInfo[]
  max: number
}

export interface SnapshotRestoreResult {
  snapshot: SnapshotInfo
  project: Project
}

/* ------------------------------------------------------------ 一键推进 & TXT 导入（M7） */
export interface AutoNextStep {
  kind: 'stage' | 'chapter'
  stage: string
  name: string
  chapter: number | null
  chapter_title: string | null
  status: string
  action: 'generate' | 'await_confirm' | 'blocked' | 'needs_human' | 'busy'
  batch?: { no: number; start: number; end: number; range_label: string } | null
}

export interface AutoStatus {
  next: AutoNextStep | null
  all_done: boolean
  project: Project
  running: boolean
}

export interface TxtPreviewChapter {
  no: number
  title: string
  word_count: number
}

export interface TxtPreviewResult {
  filename: string
  suggest_name: string
  encoding: string
  size: number
  chapter_count: number
  word_count: number
  chapters: TxtPreviewChapter[]
  more_chapters: number
  preamble_chars: number
  warnings: string[]
}

export interface TxtImportResult {
  project: Project
  imported: {
    filename: string
    encoding: string
    chapters: number
    word_count: number
    warnings: string[]
    chapter_titles: string[]
  }
}

export interface AddChapterResult {
  item: ChapterItem
  chapters: ChaptersList
}

/** 局部打磨（选中片段讨论 / 改写 / 应用）相关类型 */
export interface PolishMeta {
  provider_name?: string
  model?: string
  task?: string
  thinking?: string
  target?: string
  stage?: string
}

export interface PolishReplacement {
  start: number
  end: number
  old: string
  new: string
}

export interface PolishApplied {
  artifact: ChapterStageInfo & Artifact
  applied: number
  replaced: PolishReplacement[]
}

/** 修改清单里待应用的一处局部改写（只存在前端内存，点「应用全部」才写盘） */
export interface PolishPendingEdit {
  id: string
  selectedText: string
  revisedText: string
  wordOld: number
  wordNew: number
  adoptedAt: number
}
