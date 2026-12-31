<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, streamSSE, type AutoNextStep, type AutoStatus, type Project } from '../api'
import { countChars } from '../meta'

const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ close: []; done: [payload: { reason: string; finalized: number; steps: number }] }>()

type RowStatus = 'running' | 'awaiting_confirm' | 'confirmed' | 'blocked' | 'needs_human' | 'error'

interface StepRow {
  index: number
  kind: string
  stage: string
  name: string
  chapter: number | null
  chapterTitle: string | null
  batchLabel?: string
  status: RowStatus
  wordCount: number
  gateMsg: string
}

const loading = ref(true)
const loadErr = ref('')
const status = ref<AutoStatus | null>(null)
const autoConfirm = ref(false)
const maxChapters = ref(1)
const running = ref(false)
const finished = ref(false)
const steps = ref<StepRow[]>([])
const curText = ref('')
const thinking = ref(0)
const stopReason = ref('')
const stopMessage = ref('')
const finalizedThisRun = ref(0)
const errorMsg = ref('')
let ctrl: AbortController | null = null

const nextStep = computed<AutoNextStep | null>(() => status.value?.next ?? null)
const allDone = computed(() => !!status.value?.all_done)
const blockedReason = computed(() => {
  const n = nextStep.value
  if (!n) return ''
  if (n.action === 'blocked') return '上一处产物未通过门控，请先到对应页面重新生成或手动编辑补齐。'
  if (n.action === 'needs_human') return '上一处连续 3 次未通过门控已熔断，需要人工编辑补齐后再继续。'
  if (n.action === 'busy') return '当前有步骤正在生成中，请稍候再试。'
  return ''
})
const canStart = computed(() => !running.value && !loading.value && !!nextStep.value && !blockedReason.value)
const pct = computed(() => {
  if (!autoConfirm.value) return 0
  const limit = Math.max(1, maxChapters.value)
  return Math.min(100, Math.round((finalizedThisRun.value / limit) * 100))
})

const CIRCLED = ['①', '②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩']

function stepLabel(s: { kind: string; name: string; chapter: number | null; chapterTitle: string | null; batchLabel?: string }): string {
  if (s.kind === 'stage') return s.batchLabel ? `开书 · ${s.name} · ${s.batchLabel}` : `开书 · ${s.name}`
  return `第 ${s.chapter} 章${s.chapterTitle ? `《${s.chapterTitle}》` : ''} · ${s.name}`
}

function batchLabelOf(batch?: { range_label?: string } | null): string {
  return batch?.range_label ? `第 ${String(batch.range_label).replace(/^第\s*/, '')}` : ''
}

function nextLabel(n: AutoNextStep): string {
  return stepLabel({ kind: n.kind, name: n.name, chapter: n.chapter, chapterTitle: n.chapter_title, batchLabel: batchLabelOf(n.batch) })
}

function nextActionText(n: AutoNextStep): string {
  if (n.action === 'generate') return '待生成'
  if (n.action === 'await_confirm') return '已生成，待确认'
  if (n.action === 'blocked') return '被门控拦截'
  if (n.action === 'needs_human') return '已熔断'
  return '生成中'
}

const ROW_TEXT: Record<RowStatus, string> = {
  running: '生成中…',
  awaiting_confirm: '待确认',
  confirmed: '已确认 ✓',
  blocked: '被拦截',
  needs_human: '熔断',
  error: '出错',
}

const REASON_META: Record<string, { title: string; cls: string }> = {
  awaiting_confirm: { title: '已生成，等待你确认', cls: 'warn' },
  chapters_done: { title: '本次推进完成', cls: 'ok' },
  completed: { title: '全书已全部定稿', cls: 'ok' },
  blocked: { title: '被门控拦截，已暂停', cls: 'bad' },
  needs_human: { title: '触发熔断，已暂停', cls: 'bad' },
  busy: { title: '有步骤正在生成', cls: 'bad' },
  error: { title: '推进中断', cls: 'bad' },
  aborted: { title: '已手动停止', cls: 'warn' },
  max_steps: { title: '达到本次步数上限', cls: 'warn' },
}

const reasonMeta = computed(() => REASON_META[stopReason.value] ?? { title: '已结束', cls: 'warn' })

function findRow(index: number, stage: string, chapter: number | null): StepRow | null {
  const byIndex = steps.value.find((r) => r.index === index && r.stage === stage && r.chapter === chapter)
  if (byIndex) return byIndex
  for (let i = steps.value.length - 1; i >= 0; i--) {
    const r = steps.value[i]
    if (r.stage === stage && r.chapter === chapter && r.status !== 'confirmed') return r
  }
  return null
}

async function loadNext() {
  loading.value = true
  loadErr.value = ''
  try {
    status.value = await api<AutoStatus>(`/projects/${props.project.id}/auto/next`)
  } catch (e) {
    loadErr.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

function clampChapters() {
  const n = Math.round(Number(maxChapters.value) || 1)
  maxChapters.value = Math.min(20, Math.max(1, n))
}

async function start() {
  if (!canStart.value) return
  clampChapters()
  running.value = true
  finished.value = false
  errorMsg.value = ''
  stopReason.value = ''
  stopMessage.value = ''
  steps.value = []
  curText.value = ''
  thinking.value = 0
  finalizedThisRun.value = 0
  let stopped = false
  const c = new AbortController()
  ctrl = c
  try {
    await streamSSE(
      `/projects/${props.project.id}/auto/advance`,
      { auto_confirm: autoConfirm.value, max_chapters: maxChapters.value },
      (event, data) => {
        if (event === 'step_start') {
          steps.value.push({
            index: Number(data.index),
            kind: String(data.kind),
            stage: String(data.stage),
            name: String(data.name),
            chapter: data.chapter ?? null,
            chapterTitle: data.chapter_title ?? null,
            batchLabel: batchLabelOf(data.batch),
            status: 'running',
            wordCount: 0,
            gateMsg: '',
          })
          curText.value = ''
          thinking.value = 0
        } else if (event === 'delta') {
          curText.value += String(data.text ?? '')
        } else if (event === 'thinking') {
          thinking.value = Number(data.chars ?? 0)
        } else if (event === 'step_done') {
          const row = findRow(Number(data.index), String(data.stage), data.chapter ?? null)
          if (row) {
            row.status = String(data.status) as RowStatus
            row.wordCount = Number(data.word_count ?? 0)
            row.gateMsg = String(data.gate?.message ?? '')
          }
          curText.value = ''
          thinking.value = 0
        } else if (event === 'confirmed') {
          let row = findRow(Number(data.index), String(data.stage), data.chapter ?? null)
          if (!row) {
            row = {
              index: Number(data.index),
              kind: String(data.kind),
              stage: String(data.stage),
              name: String(data.name),
              chapter: data.chapter ?? null,
              chapterTitle: data.chapter_title ?? null,
              batchLabel: batchLabelOf(data.batch),
              status: 'confirmed',
              wordCount: 0,
              gateMsg: '',
            }
            steps.value.push(row)
          }
          row.status = 'confirmed'
        } else if (event === 'chapter_done') {
          finalizedThisRun.value = Number(data.finalized_this_run ?? finalizedThisRun.value)
        } else if (event === 'stop') {
          stopped = true
          stopReason.value = String(data.reason ?? '')
          stopMessage.value = String(data.message ?? '')
          finalizedThisRun.value = Number(data.finalized_this_run ?? finalizedThisRun.value)
          if (data.next) status.value = { next: data.next, all_done: !data.next, project: data.project, running: false }
          else if (data.project) status.value = { next: null, all_done: true, project: data.project, running: false }
        } else if (event === 'error') {
          errorMsg.value = String(data.message ?? '一键推进中断')
        }
      },
      c.signal,
    )
  } catch (e) {
    const err = e as Error
    if (err.name !== 'AbortError') errorMsg.value = err.message
  } finally {
    running.value = false
    ctrl = null
    curText.value = ''
    for (const r of steps.value) if (r.status === 'running') r.status = 'error'
    if (!stopped && !errorMsg.value) {
      stopReason.value = 'aborted'
      stopMessage.value = '已停止本次推进。已经生成并确认的内容都已保存，可以稍后再来继续。'
    }
    finished.value = true
    emit('done', { reason: stopReason.value, finalized: finalizedThisRun.value, steps: steps.value.length })
  }
}

function stop() {
  ctrl?.abort()
}

function close() {
  if (running.value) {
    ctrl?.abort()
    return
  }
  emit('close')
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && !running.value) close()
}

onMounted(() => {
  loadNext()
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  if (ctrl) ctrl.abort()
})
</script>

<template>
  <div class="modal-backdrop" @click.self="close">
    <div class="modal auto-modal" role="dialog" aria-modal="true" aria-label="一键推进">
      <button class="modal-close" aria-label="关闭" :disabled="running" @click="close">✕</button>

      <span class="eyebrow">一键推进</span>
      <h2 class="modal-title">让墨核往下写</h2>
      <p class="modal-sub">
        《{{ project.name }}》· 从当前进度接着做：开书五环节还没走完就接着走，走完了就逐章写。门控不放行、模型出错时会自动停下来。
      </p>

      <div v-if="loadErr" class="error-text">{{ loadErr }}</div>
      <div v-else-if="loading" class="am-loading">正在读取作品进度…</div>

      <template v-else>
        <!-- 下一步 -->
        <div v-if="nextStep" class="am-next">
          <span class="am-next-label">下一步</span>
          <b class="am-next-name">{{ nextLabel(nextStep) }}</b>
          <span class="tag" :class="nextStep.action === 'generate' || nextStep.action === 'await_confirm' ? 'tag-gold' : 'tag-accent'">
            {{ nextActionText(nextStep) }}
          </span>
        </div>
        <div v-else-if="allDone" class="am-next">
          <span class="am-next-label">下一步</span>
          <b class="am-next-name">没有可推进的步骤</b>
          <span class="tag tag-jade">已全部定稿 ✓</span>
        </div>
        <p v-if="allDone" class="am-note">
          全书章节都已定稿。可以回工作台导出全书 TXT；想继续写，就在章节工作区左栏「＋ 新增章节」加下一章。
        </p>
        <p v-else-if="blockedReason" class="am-note bad">{{ blockedReason }}</p>

        <!-- 模式选择 -->
        <div class="am-modes" :class="{ disabled: running || finished }">
          <label class="am-mode" :class="{ sel: !autoConfirm }">
            <input type="radio" name="am-mode" :value="false" :disabled="running || finished" :checked="!autoConfirm" @change="autoConfirm = false" />
            <span class="am-mode-body">
              <b>单步：生成下一处，停下等我看</b>
              <span>只生成当前这一处（一个环节或一章的一个环节），产出后停在「待确认」，你确认后再点下一次。</span>
            </span>
          </label>
          <label class="am-mode" :class="{ sel: autoConfirm }">
            <input type="radio" name="am-mode" :value="true" :disabled="running || finished" :checked="autoConfirm" @change="autoConfirm = true" />
            <span class="am-mode-body">
              <b>自动确认：一路往下写</b>
              <span>门控通过的环节 / 章节自动确认，连续写完并定稿指定章数；遇到被拦截、熔断、出错会自动停下等你处理。</span>
            </span>
          </label>
          <div v-if="autoConfirm" class="am-limit">
            <label for="am-max">本次最多定稿</label>
            <input id="am-max" v-model.number="maxChapters" class="input am-max" type="number" min="1" max="20" :disabled="running || finished" />
            <span>章（1–20）</span>
            <span class="am-limit-hint">只会统计本次新定稿的章；开书五环节不计入。</span>
          </div>
        </div>

        <!-- 进度 -->
        <div v-if="steps.length || running" class="am-progress">
          <div v-if="autoConfirm" class="am-bar"><span :style="{ width: pct + '%' }"></span></div>
          <ol class="am-steps">
            <li v-for="(r, i) in steps" :key="i" class="am-step" :class="r.status">
              <span class="am-idx">{{ CIRCLED[i] ?? i + 1 }}</span>
              <span class="am-step-name">{{ stepLabel(r) }}</span>
              <span v-if="r.wordCount" class="am-words">{{ r.wordCount }} 字</span>
              <span class="am-state">{{ ROW_TEXT[r.status] }}</span>
              <p v-if="r.gateMsg && (r.status === 'blocked' || r.status === 'needs_human')" class="am-gate">{{ r.gateMsg }}</p>
            </li>
          </ol>
          <div v-if="running" class="am-stream">
            <div class="am-stream-head">
              <span class="wave"><i></i><i></i><i></i></span>
              <span v-if="curText">正在输出… {{ countChars(curText) }} 字</span>
              <span v-else-if="thinking">模型正在推理，已深度思考 {{ thinking }} 字…</span>
              <span v-else>正在等待模型响应…</span>
            </div>
            <div v-if="curText" class="am-stream-text">{{ curText.slice(-600) }}</div>
          </div>
        </div>

        <div v-if="errorMsg" class="error-text">{{ errorMsg }}</div>

        <div v-if="finished && stopMessage" class="am-result" :class="reasonMeta.cls">
          <b>{{ reasonMeta.title }}</b>
          <span>{{ stopMessage }}</span>
        </div>

        <div class="modal-foot">
          <span class="hint">
            <template v-if="running">可随时停止；已经确认的步骤不会丢。</template>
            <template v-else-if="finished">已刷新作品进度{{ finalizedThisRun ? `，本次定稿 ${finalizedThisRun} 章` : '' }}。</template>
            <template v-else>记忆库（四本账）不会自动归纳：每章定稿后可在章节页右栏手动归纳。</template>
          </span>
          <template v-if="running">
            <button type="button" class="btn btn-ghost" @click="stop">■ 停止推进</button>
          </template>
          <template v-else-if="finished">
            <button type="button" class="btn btn-ghost" @click="close">关闭</button>
            <button type="button" class="btn btn-primary" @click="close">完成</button>
          </template>
          <template v-else>
            <button type="button" class="btn btn-ghost" @click="close">取消</button>
            <button type="button" class="btn btn-primary" :disabled="!canStart" @click="start">
              {{ autoConfirm ? `开始推进（最多 ${Math.min(20, Math.max(1, Number(maxChapters) || 1))} 章）→` : '生成下一步 →' }}
            </button>
          </template>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.auto-modal {
  width: min(660px, 100%);
}
.eyebrow {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--accent);
}
.modal-title {
  margin-top: 4px;
  font-size: 23px;
  font-weight: 700;
}
.modal-sub {
  margin: 4px 0 2px;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}
.am-loading {
  padding: 18px 0;
  font-size: 13px;
  color: var(--ink-3);
}
.am-next {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 14px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface-2);
}
.am-next-label {
  font-size: 11.5px;
  color: var(--ink-3);
  letter-spacing: 0.04em;
}
.am-next-name {
  font-family: var(--font-serif);
  font-size: 15px;
  flex: 1;
}
.am-note {
  margin: 8px 0 0;
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}
.am-note.bad {
  color: var(--danger);
}
.am-modes {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.am-modes.disabled {
  opacity: 0.85;
}
.am-mode {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}
.am-mode:hover {
  border-color: var(--line-strong);
}
.am-mode.sel {
  border-color: var(--accent);
  background: #fffaf6;
  box-shadow: inset 0 0 0 1px var(--accent);
}
.am-mode input {
  margin-top: 3px;
  accent-color: var(--accent);
}
.am-mode-body {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.am-mode-body b {
  font-size: 13.5px;
  font-weight: 600;
}
.am-mode-body span {
  font-size: 12px;
  line-height: 1.6;
  color: var(--ink-2);
}
.am-limit {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 4px 2px 0;
  font-size: 12.5px;
  color: var(--ink-2);
}
.am-max {
  width: 72px;
  height: 32px;
  padding: 0 8px;
  text-align: center;
}
.am-limit-hint {
  font-size: 11.5px;
  color: var(--ink-3);
}
.am-progress {
  margin-top: 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 12px 14px;
  background: var(--surface);
}
.am-bar {
  height: 6px;
  border-radius: 999px;
  background: var(--surface-2);
  overflow: hidden;
  margin-bottom: 10px;
}
.am-bar span {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
  transition: width 0.25s ease;
}
.am-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.am-step {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12.5px;
  line-height: 1.6;
}
.am-step .am-idx {
  color: var(--ink-3);
  min-width: 18px;
}
.am-step-name {
  font-family: var(--font-serif);
  font-size: 13.5px;
  flex: 1 1 auto;
}
.am-words {
  font-size: 11.5px;
  color: var(--ink-3);
}
.am-state {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--ink-2);
}
.am-step.confirmed .am-state {
  color: var(--jade);
}
.am-step.awaiting_confirm .am-state {
  color: var(--gold);
}
.am-step.blocked .am-state,
.am-step.needs_human .am-state,
.am-step.error .am-state {
  color: var(--danger);
}
.am-step.awaiting_confirm .am-step-name,
.am-step.blocked .am-step-name,
.am-step.needs_human .am-step-name {
  flex-basis: auto;
}
.am-gate {
  flex-basis: 100%;
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--danger);
}
.am-stream {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
}
.am-stream-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--ink-2);
}
.am-stream-text {
  margin-top: 6px;
  max-height: 96px;
  overflow: hidden;
  white-space: pre-wrap;
  font-size: 12px;
  line-height: 1.7;
  color: var(--ink-3);
  mask-image: linear-gradient(to bottom, transparent, #000 30%);
  -webkit-mask-image: linear-gradient(to bottom, transparent, #000 30%);
}
.am-result {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 12.5px;
  line-height: 1.6;
  border: 1px solid var(--line);
  background: var(--surface-2);
}
.am-result b {
  font-size: 13px;
}
.am-result.ok {
  border-color: #b9d6cd;
  background: var(--jade-soft);
  color: var(--jade);
}
.am-result.warn {
  border-color: #e4d2a8;
  background: var(--gold-soft);
  color: var(--gold);
}
.am-result.bad {
  border-color: #e6c1b8;
  background: var(--danger-soft);
  color: var(--danger);
}
.wave {
  display: inline-flex;
  gap: 3px;
  align-items: flex-end;
  height: 12px;
}
.wave i {
  width: 3px;
  height: 5px;
  background: var(--accent);
  border-radius: 1px;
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
    height: 4px;
  }
  50% {
    height: 12px;
  }
}
@media (max-width: 560px) {
  .modal-foot {
    flex-wrap: wrap;
  }
  .modal-foot .hint {
    flex-basis: 100%;
  }
}
</style>
