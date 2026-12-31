<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  api,
  streamSSE,
  type ApiError,
  type PolishApplied,
  type PolishMeta,
  type PolishPendingEdit,
} from '../api'
import MdView from './MdView.vue'

/**
 * 局部打磨面板（方案 C）
 * - 桌面（≥1024px）：停在右侧栏位，不遮正文，可继续划下一段话
 * - 手机（<1024px）：底部抽屉（约 90vh）+ 遮罩
 * 三个页签：
 *   💬 讨论 —— 多轮问答，只聊当前选区，只读不改稿
 *   ✏️ 改写 —— 只让模型改写当前选区，先看「原文 vs 改写」对照，再「采用改写，加入清单」
 *   📋 清单 —— 攒起来的待应用修改，逐条可撤销；「应用全部」一次写盘（版本号 +1、门控只重跑一次）
 */
type Tab = 'discuss' | 'rewrite' | 'list'

const props = defineProps<{
  projectId: string
  target: 'stage' | 'chapter'
  stage: string
  chapterNo?: number | null
  stageName: string
  baseRev: number
  selectedText: string
  initialMode?: Tab
  selectionSeq?: number
  pending: PolishPendingEdit[]
  discussModel?: string
  rewriteModel?: string
}>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'applied', result: PolishApplied): void
  (e: 'update:pending', list: PolishPendingEdit[]): void
  (e: 'adopted', edit: PolishPendingEdit): void
  (e: 'refresh'): void
}>()

interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
}

/* 桌面停靠 / 手机底部抽屉 */
const docked = ref(true)
let mql: MediaQueryList | null = null
function onMqlChange(e: MediaQueryListEvent) {
  docked.value = e.matches
}

const tab = ref<Tab>(props.initialMode === 'rewrite' ? 'rewrite' : props.initialMode === 'list' ? 'list' : 'discuss')
const selCount = computed(() => props.selectedText.replace(/\s+/g, '').length)

/* ---------------------------------------------------------------- 当前选区（锁定） */
const chat = ref<ChatMsg[]>([])
const question = ref('')
const asking = ref(false)
const askErr = ref('')
const askThinking = ref(0)
const askMeta = ref<PolishMeta | null>(null)
const chatBodyEl = ref<HTMLElement | null>(null)
let askCtrl: AbortController | null = null

const instruction = ref('')
const reference = ref('')
const rewriting = ref(false)
const rewriteErr = ref('')
const rewriteThinking = ref(0)
const rewriteMeta = ref<PolishMeta | null>(null)
const streamDraft = ref('')
const rewritten = ref('')
let rwCtrl: AbortController | null = null

/* 清单应用状态（放在 resetCurrent 之前，避免声明顺序问题） */
const applying = ref(false)
const applyErr = ref('')
const applyErrIdx = ref<number | null>(null)
const applyErrStatus = ref<number | null>(null)

function resetCurrent() {
  chat.value = []
  question.value = ''
  asking.value = false
  askErr.value = ''
  askThinking.value = 0
  askMeta.value = null
  instruction.value = ''
  reference.value = ''
  rewriting.value = false
  rewriteErr.value = ''
  rewriteThinking.value = 0
  rewriteMeta.value = null
  streamDraft.value = ''
  rewritten.value = ''
  applyErr.value = ''
  applyErrIdx.value = null
  applyErrStatus.value = null
}

function abortStreams() {
  askCtrl?.abort()
  askCtrl = null
  rwCtrl?.abort()
  rwCtrl = null
}

watch(
  () => props.selectionSeq,
  () => {
    abortStreams()
    resetCurrent()
    tab.value = props.initialMode === 'rewrite' ? 'rewrite' : props.initialMode === 'list' ? 'list' : 'discuss'
  },
)
watch(
  () => props.selectedText,
  (text) => {
    if (!text) {
      abortStreams()
      resetCurrent()
    }
  },
)

/* ---------------------------------------------------------------- 讨论 */
const ASK_CHIPS = ['这段写得怎么样？有什么问题？', '怎么改更有爽感 / 张力？', '有没有和上下文矛盾的地方？']

function scrollChat() {
  nextTick(() => {
    const el = chatBodyEl.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

function targetPayload() {
  return {
    target: props.target,
    stage: props.stage,
    chapter_no: props.target === 'chapter' ? (props.chapterNo ?? null) : null,
    selected_text: props.selectedText,
  }
}

async function ask() {
  const q = question.value.trim()
  if (!q || asking.value || !props.selectedText) return
  askErr.value = ''
  chat.value.push({ role: 'user', content: q })
  question.value = ''
  const messages = chat.value.filter((m) => m.content.trim()).map((m) => ({ role: m.role, content: m.content }))
  chat.value.push({ role: 'assistant', content: '' })
  const asst = chat.value[chat.value.length - 1]
  asking.value = true
  askThinking.value = 0
  const ctrl = new AbortController()
  askCtrl = ctrl
  scrollChat()
  try {
    await streamSSE(
      `/projects/${props.projectId}/polish/discuss`,
      { ...targetPayload(), messages },
      (event, data) => {
        if (event === 'meta') askMeta.value = data as PolishMeta
        else if (event === 'thinking') askThinking.value = data.chars as number
        else if (event === 'delta') {
          asst.content += data.text as string
          scrollChat()
        } else if (event === 'error') {
          askErr.value = data.message as string
        } else if (event === 'done') {
          if (typeof data.text === 'string' && data.text.trim()) asst.content = data.text
          askThinking.value = 0
          scrollChat()
        }
      },
      ctrl.signal,
    )
  } catch (e) {
    const err = e as Error
    if (err.name !== 'AbortError') askErr.value = err.message || '讨论请求失败'
  } finally {
    asking.value = false
    if (askCtrl === ctrl) askCtrl = null
    askThinking.value = 0
    if (!asst.content.trim()) {
      const i = chat.value.indexOf(asst)
      if (i !== -1) chat.value.splice(i, 1)
    }
  }
}

function stopAsk() {
  askCtrl?.abort()
}

function useChip(chip: string) {
  question.value = chip
}

function useSuggestion(text: string) {
  reference.value = text.trim()
  instruction.value = '按这条讨论建议改写：' + text.trim().slice(0, 300)
  tab.value = 'rewrite'
  rewriteErr.value = ''
  applyErr.value = ''
}

/* ---------------------------------------------------------------- 改写 */
const QUICK = ['更紧凑，删掉多余的字', '更口语化、更有画面感', '加强冲突和爽感', '补充动作与细节', '润色文笔，去掉翻译腔', '再扩写一些']

const previewText = computed(() => (rewritten.value || streamDraft.value || '').trim())
const deltaWc = computed(() => previewText.value.replace(/\s+/g, '').length)

function addQuick(q: string) {
  const cur = instruction.value.trim()
  if (!cur) {
    instruction.value = q
  } else if (!cur.includes(q)) {
    instruction.value = cur.replace(/[；;]\s*$/, '') + '；' + q
  }
}

async function runRewrite() {
  const ins = instruction.value.trim()
  if (!ins) {
    rewriteErr.value = '先写下改写要求，或点下面的快捷要求'
    return
  }
  if (rewriting.value || !props.selectedText) return
  rewriting.value = true
  rewriteErr.value = ''
  applyErr.value = ''
  applyErrIdx.value = null
  rewritten.value = ''
  streamDraft.value = ''
  rewriteThinking.value = 0
  const ctrl = new AbortController()
  rwCtrl = ctrl
  try {
    await streamSSE(
      `/projects/${props.projectId}/polish/rewrite`,
      { ...targetPayload(), instruction: ins, reference: reference.value },
      (event, data) => {
        if (event === 'meta') rewriteMeta.value = data as PolishMeta
        else if (event === 'thinking') rewriteThinking.value = data.chars as number
        else if (event === 'delta') streamDraft.value += data.text as string
        else if (event === 'error') rewriteErr.value = data.message as string
        else if (event === 'done') {
          rewritten.value = (typeof data.text === 'string' && data.text) || streamDraft.value.trim()
          rewriteThinking.value = 0
        }
      },
      ctrl.signal,
    )
  } catch (e) {
    const err = e as Error
    if (err.name !== 'AbortError') rewriteErr.value = err.message || '改写请求失败'
  } finally {
    rewriting.value = false
    if (rwCtrl === ctrl) rwCtrl = null
    rewriteThinking.value = 0
  }
}

function stopRewrite() {
  rwCtrl?.abort()
}

function regenerate() {
  rewritten.value = ''
  streamDraft.value = ''
  applyErr.value = ''
  applyErrIdx.value = null
  runRewrite()
}

function discardRewrite() {
  rewritten.value = ''
  streamDraft.value = ''
  rewriteErr.value = ''
}

function adoptRewrite() {
  const revised = rewritten.value.trim()
  if (!revised || !props.selectedText) return
  const existing = props.pending.find((e) => e.selectedText === props.selectedText)
  const edit: PolishPendingEdit = {
    id: existing?.id ?? `pe_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    selectedText: props.selectedText,
    revisedText: revised,
    wordOld: selCount.value,
    wordNew: revised.replace(/\s+/g, '').length,
    adoptedAt: Date.now(),
  }
  const list = existing ? props.pending.map((e) => (e.id === existing.id ? edit : e)) : [...props.pending, edit]
  emit('update:pending', list)
  emit('adopted', edit)
  // 本段草稿清空，切到「清单」给作者确认；父组件会清掉当前选区
  chat.value = []
  instruction.value = ''
  reference.value = ''
  rewritten.value = ''
  streamDraft.value = ''
  rewriteErr.value = ''
  applyErr.value = ''
  applyErrIdx.value = null
  tab.value = 'list'
}

/* ---------------------------------------------------------------- 修改清单 */
const expandedId = ref<string | null>(null)

function toggleExpand(id: string) {
  expandedId.value = expandedId.value === id ? null : id
}

function removePending(id: string) {
  if (applying.value) return
  emit(
    'update:pending',
    props.pending.filter((e) => e.id !== id),
  )
  if (expandedId.value === id) expandedId.value = null
  applyErr.value = ''
  applyErrIdx.value = null
  applyErrStatus.value = null
}

async function applyAll() {
  if (!props.pending.length || applying.value) return
  applying.value = true
  applyErr.value = ''
  applyErrIdx.value = null
  applyErrStatus.value = null
  try {
    const res = await api<PolishApplied>(`/projects/${props.projectId}/polish/apply`, {
      method: 'POST',
      body: JSON.stringify({
        target: props.target,
        stage: props.stage,
        chapter_no: props.target === 'chapter' ? (props.chapterNo ?? null) : null,
        base_rev: props.baseRev,
        edits: props.pending.map((e) => ({ selected_text: e.selectedText, revised_text: e.revisedText })),
      }),
    })
    emit('update:pending', [])
    emit('applied', res)
  } catch (e) {
    const err = e as ApiError
    applyErr.value = err.message || '应用修改失败'
    applyErrStatus.value = err.status ?? null
    const m = /第\s*(\d+)\s*条/.exec(applyErr.value)
    applyErrIdx.value = m ? Number(m[1]) : null
  } finally {
    applying.value = false
  }
}

function refreshAfterConflict() {
  applyErr.value = ''
  applyErrIdx.value = null
  applyErrStatus.value = null
  emit('refresh')
}

/* ---------------------------------------------------------------- 其他 */
const busy = computed(() => asking.value || rewriting.value || applying.value)
function close() {
  if (busy.value) return
  emit('close')
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && docked.value && !busy.value) close()
}
onMounted(() => {
  mql = window.matchMedia('(min-width: 1024px)')
  docked.value = mql.matches
  mql.addEventListener('change', onMqlChange)
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  mql?.removeEventListener('change', onMqlChange)
  window.removeEventListener('keydown', onKey)
  abortStreams()
})
</script>

<template>
  <Teleport to="body" :disabled="docked">
    <div class="polish-host" :class="docked ? 'docked' : 'sheet'">
      <div v-if="!docked" class="pp-backdrop" @click.self="close"></div>
      <aside class="polish-panel" role="dialog" :aria-modal="!docked" aria-label="局部打磨">
        <header class="pp-head">
          <div class="pp-title">
            <span class="pp-tag">局部打磨</span>
            <h3>{{ stageName }} · 第 {{ baseRev }} 版</h3>
          </div>
          <button class="pp-x" title="关闭" aria-label="关闭" :disabled="busy" @click="close">✕</button>
        </header>

        <section class="pp-sel" :class="{ empty: !selectedText }" aria-label="当前选区">
          <template v-if="selectedText">
            <div class="pp-sel-label">
              当前选区 · {{ selCount }} 字
              <span class="pp-sel-tip">在正文里重新划选即可换一段</span>
            </div>
            <blockquote class="pp-sel-text">{{ selectedText }}</blockquote>
          </template>
          <div v-else class="pp-sel-empty">在正文里选中一段文字，就能针对它讨论或改写；改好的片段先放进「清单」，一次应用。</div>
        </section>

        <nav class="pp-tabs" role="tablist">
          <button role="tab" :aria-selected="tab === 'discuss'" :class="{ on: tab === 'discuss' }" @click="tab = 'discuss'">
            💬 讨论
          </button>
          <button role="tab" :aria-selected="tab === 'rewrite'" :class="{ on: tab === 'rewrite' }" @click="tab = 'rewrite'">
            ✏️ 改写
          </button>
          <button role="tab" :aria-selected="tab === 'list'" :class="{ on: tab === 'list' }" @click="tab = 'list'">
            📋 清单 <span v-if="pending.length" class="pp-count">{{ pending.length }}</span>
          </button>
          <span v-if="tab !== 'list'" class="pp-route">
            <template v-if="tab === 'discuss'">模型：{{ discussModel || '按「审查」环节路由' }}</template>
            <template v-else>模型：{{ rewriteModel || '按「定稿」环节路由' }}</template>
          </span>
        </nav>

        <!-- 💬 讨论 -->
        <div v-if="tab === 'discuss'" class="pp-body discuss">
          <div v-if="!selectedText" class="pp-need-sel">
            <p>先在正文里选中一段文字，再点浮动工具条上的「💬 讨论」。</p>
            <button v-if="pending.length" class="btn btn-ghost btn-sm" @click="tab = 'list'">查看修改清单（{{ pending.length }} 处）→</button>
          </div>
          <template v-else>
            <div ref="chatBodyEl" class="pp-chat">
              <div v-if="!chat.length" class="pp-empty">
                <p>针对选中的这段文字提问、聊改法，不会改动正文。</p>
                <p class="pp-empty-sub">想好怎么改了，可以让它「按这条建议改写」，也可以直接切到「改写」页签。</p>
                <div class="pp-chips">
                  <button v-for="c in ASK_CHIPS" :key="c" class="pp-chip" :disabled="asking" @click="useChip(c)">{{ c }}</button>
                </div>
              </div>
              <template v-for="(m, i) in chat" :key="i">
                <div v-if="m.role === 'user'" class="msg user">
                  <div class="bubble">{{ m.content }}</div>
                </div>
                <div v-else class="msg assistant">
                  <div class="bubble">
                    <div v-if="!m.content && asking" class="pp-wait">
                      <span class="pp-dots"><i></i><i></i><i></i></span>
                      {{ askThinking ? `模型思考中（已思考 ${askThinking} 字）…` : '正在组织回答…' }}
                    </div>
                    <MdView v-else :content="m.content" />
                  </div>
                  <div v-if="m.content && !asking && askErr === ''" class="msg-actions">
                    <button class="btn btn-ghost btn-sm" @click="useSuggestion(m.content)">按这条建议改写 →</button>
                  </div>
                </div>
              </template>
              <div v-if="askErr" class="pp-err inline">
                <span>{{ askErr }}</span>
                <router-link v-if="/模型|Key|路由/.test(askErr)" to="/settings/models" class="pp-link">去配置模型 →</router-link>
              </div>
            </div>
            <div class="pp-input">
              <textarea
                v-model="question"
                class="textarea"
                rows="2"
                placeholder="比如：这段打脸的爽感够不够？怎么改更带劲？（Enter 发送，Shift+Enter 换行）"
                :disabled="asking"
                @keydown.enter.exact.prevent="ask"
              ></textarea>
              <div class="pp-input-foot">
                <span class="pp-hint">讨论会带上选中的片段和当前正文上下文，多轮连续对话</span>
                <button v-if="asking" class="btn btn-ghost btn-sm" @click="stopAsk">■ 停止</button>
                <button v-else class="btn btn-primary btn-sm" :disabled="!question.trim()" @click="ask">发送</button>
              </div>
            </div>
          </template>
        </div>

        <!-- ✏️ 改写 -->
        <div v-else-if="tab === 'rewrite'" class="pp-body rewrite">
          <div v-if="!selectedText" class="pp-need-sel">
            <p>先在正文里选中一段文字，再点浮动工具条上的「✏️ 改写」。</p>
            <button v-if="pending.length" class="btn btn-ghost btn-sm" @click="tab = 'list'">查看修改清单（{{ pending.length }} 处）→</button>
          </div>
          <template v-else>
            <div class="pp-form">
              <div class="pp-label">改写要求</div>
              <textarea
                v-model="instruction"
                class="textarea"
                rows="2"
                placeholder="比如：更口语化，压缩到 80 字以内，突出打脸后的反差"
                :disabled="rewriting"
              ></textarea>
              <div class="pp-chips">
                <button v-for="q in QUICK" :key="q" class="pp-chip" :disabled="rewriting" @click="addQuick(q)">{{ q }}</button>
              </div>
              <div v-if="reference" class="pp-ref">
                <div class="pp-ref-head">
                  <span>已附带讨论结论作为参考</span>
                  <button class="pp-link" @click="reference = ''">移除</button>
                </div>
                <div class="pp-ref-text">{{ reference.length > 140 ? reference.slice(0, 140) + '…' : reference }}</div>
              </div>
              <div class="pp-generate">
                <button v-if="rewriting" class="btn btn-ghost btn-sm" @click="stopRewrite">■ 停止生成</button>
                <button
                  v-else
                  class="btn btn-sm"
                  :class="rewritten ? 'btn-ghost' : 'btn-primary'"
                  :disabled="!instruction.trim()"
                  @click="runRewrite"
                >
                  {{ rewritten ? '重新生成改写' : '生成改写' }}
                </button>
                <span class="pp-hint">只让模型重写选中片段；点「采用改写」会先加入修改清单，不会立刻改动正文</span>
              </div>
            </div>

            <div v-if="rewriteErr" class="pp-err inline">
              <span>{{ rewriteErr }}</span>
              <router-link v-if="/模型|Key|路由/.test(rewriteErr)" to="/settings/models" class="pp-link">去配置模型 →</router-link>
            </div>

            <div v-if="rewriting || previewText" class="pp-result">
              <div class="pp-col">
                <div class="pp-label">原文</div>
                <div class="pp-text old">{{ selectedText }}</div>
              </div>
              <div class="pp-col">
                <div class="pp-label">
                  改写后
                  <span v-if="previewText" class="pp-wc">{{ deltaWc }} 字（原文 {{ selCount }} 字）</span>
                  <span v-if="rewriting" class="pp-wc">生成中…</span>
                </div>
                <div v-if="rewriting && !previewText" class="pp-text waiting">
                  <span class="pp-dots"><i></i><i></i><i></i></span>
                  {{ rewriteThinking ? `模型思考中（已思考 ${rewriteThinking} 字）…` : '正在生成改写…' }}
                </div>
                <div v-else class="pp-text new" :class="{ streaming: rewriting }">{{ previewText }}</div>
              </div>
            </div>

            <div v-if="rewritten && !rewriting" class="pp-adopt">
              <button class="btn btn-primary" @click="adoptRewrite">✓ 采用改写，加入清单</button>
              <button class="btn btn-ghost btn-sm" @click="regenerate">重新生成</button>
              <button class="pp-link" @click="discardRewrite">放弃</button>
              <span class="pp-hint">加入清单后可以继续选下一段；最后在清单里一次应用（版本号只 +1、门控只重跑一次）</span>
            </div>
          </template>
        </div>

        <!-- 📋 修改清单 -->
        <div v-else class="pp-body list">
          <div v-if="!pending.length" class="pp-empty-list">
            <p class="pp-empty-title">还没有待应用的修改</p>
            <p>选中正文 → 改写 → 点「✓ 采用改写，加入清单」，就会攒在这里；攒够一次「应用全部」，版本只升一次。</p>
          </div>
          <template v-else>
            <div class="pp-list-hint">逐条检查后一次应用；应用前不会改动正文。</div>
            <div v-for="(e, i) in pending" :key="e.id" class="pe-item" :class="{ bad: applyErrIdx === i + 1 }">
              <div class="pe-head">
                <span class="pe-no">{{ i + 1 }}</span>
                <span class="pe-wc">{{ e.wordOld }} → {{ e.wordNew }} 字</span>
                <button class="pp-link pe-del" :disabled="applying" @click="removePending(e.id)">撤销</button>
              </div>
              <div class="pe-block">
                <div class="pe-tag old">原文</div>
                <div class="pe-text old" :class="{ clamp: expandedId !== e.id }">{{ e.selectedText }}</div>
              </div>
              <div class="pe-block">
                <div class="pe-tag new">改写</div>
                <div class="pe-text new" :class="{ clamp: expandedId !== e.id }">{{ e.revisedText }}</div>
              </div>
              <button v-if="(e.selectedText + e.revisedText).length > 120" class="pp-link pe-expand" @click="toggleExpand(e.id)">
                {{ expandedId === e.id ? '收起 ↑' : '展开全文 ↓' }}
              </button>
            </div>
          </template>
        </div>

        <div v-if="applyErr" class="pp-err pp-apply-err">
          <span>{{ applyErr }}</span>
          <button
            v-if="applyErrStatus === 409 || /刷新/.test(applyErr)"
            class="pp-link"
            :disabled="applying"
            @click="refreshAfterConflict"
          >
            刷新正文
          </button>
        </div>

        <footer v-if="pending.length" class="pp-applybar">
          <div class="pp-apply-note">
            共 {{ pending.length }} 处待应用 · 一次写盘：版本号 +1、重过门控；已确认产物保持已确认
          </div>
          <button class="btn btn-primary pp-apply-btn" :disabled="applying" @click="applyAll">
            {{ applying ? '正在应用…' : `应用全部（${pending.length} 处）· 第 ${baseRev} 版 → 第 ${baseRev + 1} 版` }}
          </button>
        </footer>
        <footer v-else class="pp-foot">讨论与改写只读取当前产物；点「应用全部」前不会改动正文。</footer>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
/* ---------------- 容器：桌面停靠 / 手机底部抽屉 ---------------- */
.polish-host.docked {
  position: sticky;
  top: 78px;
  min-width: 0;
  align-self: start;
}
.polish-host.sheet {
  position: fixed;
  inset: 0;
  z-index: 88;
  display: flex;
  align-items: flex-end;
}
.pp-backdrop {
  position: absolute;
  inset: 0;
  background: rgba(31, 29, 26, 0.36);
}
.polish-panel {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  box-shadow: 0 1px 2px rgba(31, 29, 26, 0.03);
}
.polish-host.docked .polish-panel {
  max-height: calc(100vh - 96px);
  z-index: 65;
}
.polish-host.sheet .polish-panel {
  position: relative;
  width: 100%;
  height: 90vh;
  height: 90dvh;
  border-radius: 14px 14px 0 0;
  border-left: none;
  border-top: 1px solid var(--line-strong);
  box-shadow: 0 -8px 30px rgba(31, 29, 26, 0.22);
  padding-bottom: env(safe-area-inset-bottom, 0px);
}

.pp-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 13px 14px 10px;
  border-bottom: 1px solid var(--line);
  flex: none;
}
.pp-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.pp-title h3 {
  font-size: 15px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.pp-tag {
  flex: none;
  font-family: var(--font-serif);
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
  border: 1px solid var(--accent);
  border-radius: 5px;
  padding: 1px 6px;
  letter-spacing: 0.06em;
}
.pp-x {
  flex: none;
  border: none;
  background: transparent;
  cursor: pointer;
  color: var(--ink-3);
  font-size: 16px;
  padding: 4px 8px;
  border-radius: 6px;
}
.pp-x:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--ink);
}
.pp-x:disabled {
  opacity: 0.4;
  cursor: default;
}

/* 当前选区 */
.pp-sel {
  margin: 10px 14px 0;
  padding: 8px 10px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-left: 3px solid var(--accent);
  border-radius: 6px;
  flex: none;
}
.pp-sel.empty {
  border-left-color: var(--line-strong);
  background: transparent;
  border-style: dashed;
}
.pp-sel-label {
  font-size: 11px;
  color: var(--ink-3);
  margin-bottom: 2px;
  letter-spacing: 0.04em;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pp-sel-tip {
  color: var(--ink-3);
  opacity: 0.85;
  letter-spacing: 0;
}
.pp-sel-text {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink);
  max-height: 84px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.pp-sel-empty {
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.6;
  padding: 2px 0;
}

/* 页签 */
.pp-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 8px 14px 0;
  border-bottom: 1px solid var(--line);
  flex: none;
}
.pp-tabs button {
  border: none;
  background: transparent;
  cursor: pointer;
  padding: 6px 10px 8px;
  font-size: 13px;
  color: var(--ink-2);
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.pp-tabs button.on {
  color: var(--accent);
  font-weight: 700;
  border-bottom-color: var(--accent);
}
.pp-count {
  display: inline-grid;
  place-items: center;
  min-width: 17px;
  height: 17px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-size: 10.5px;
  font-weight: 700;
  line-height: 1;
}
.pp-route {
  margin-left: auto;
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 150px;
}

.pp-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: auto;
}
.pp-body.discuss {
  overflow: hidden;
}
.pp-need-sel {
  padding: 22px 16px;
  font-size: 13px;
  color: var(--ink-2);
  line-height: 1.7;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}
.pp-need-sel p {
  margin: 0;
}

/* 讨论 */
.pp-chat {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pp-empty {
  color: var(--ink-2);
  font-size: 13px;
  padding: 4px 0;
}
.pp-empty p {
  margin: 0 0 6px;
}
.pp-empty-sub {
  color: var(--ink-3);
  font-size: 12px;
}
.pp-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.pp-chip {
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink-2);
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
  line-height: 1.5;
}
.pp-chip:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.pp-chip:disabled {
  opacity: 0.5;
  cursor: default;
}
.msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-width: 100%;
}
.msg.user {
  align-items: flex-end;
}
.msg.assistant {
  align-items: flex-start;
}
.msg .bubble {
  max-width: 94%;
  padding: 8px 11px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.65;
  word-break: break-word;
}
.msg.user .bubble {
  background: var(--accent);
  color: #fff;
  white-space: pre-wrap;
  border-bottom-right-radius: 3px;
}
.msg.assistant .bubble {
  background: #fff;
  border: 1px solid var(--line);
  border-bottom-left-radius: 3px;
  width: fit-content;
}
.msg-actions {
  padding-left: 2px;
}
.msg-actions .btn {
  padding: 2px 8px;
  font-size: 12px;
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  background: var(--surface);
  color: var(--accent);
  cursor: pointer;
}
.pp-wait,
.pp-text.waiting {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-3);
  font-size: 12px;
}
.pp-dots {
  display: inline-flex;
  gap: 3px;
  align-items: center;
}
.pp-dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
  opacity: 0.35;
  animation: pp-blink 1.1s infinite ease-in-out;
}
.pp-dots i:nth-child(2) {
  animation-delay: 0.18s;
}
.pp-dots i:nth-child(3) {
  animation-delay: 0.36s;
}
@keyframes pp-blink {
  0%,
  80%,
  100% {
    opacity: 0.25;
    transform: translateY(0);
  }
  40% {
    opacity: 1;
    transform: translateY(-2px);
  }
}
.pp-input {
  border-top: 1px solid var(--line);
  padding: 10px 14px 12px;
  background: var(--surface);
  flex: none;
}
.pp-input textarea {
  resize: vertical;
  min-height: 56px;
}
.pp-input-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.pp-hint {
  flex: 1;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.45;
}

/* 改写 */
.pp-body.rewrite {
  padding: 12px 14px 14px;
  gap: 10px;
}
.pp-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--ink-2);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.pp-wc {
  font-weight: 400;
  color: var(--ink-3);
  font-size: 11px;
}
.pp-form textarea {
  resize: vertical;
  min-height: 56px;
}
.pp-ref {
  margin-top: 8px;
  padding: 6px 9px;
  border: 1px dashed var(--line-strong);
  border-radius: 6px;
  background: var(--surface-2);
  font-size: 12px;
}
.pp-ref-head {
  display: flex;
  justify-content: space-between;
  color: var(--ink-2);
  margin-bottom: 2px;
}
.pp-ref-text {
  color: var(--ink-3);
  line-height: 1.5;
}
.pp-link {
  border: none;
  background: transparent;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
  padding: 0 2px;
}
.pp-link:disabled {
  opacity: 0.45;
  cursor: default;
}
.pp-generate {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  flex-wrap: wrap;
}
.pp-generate .btn {
  flex: none;
}
.pp-generate .pp-hint {
  flex-basis: 100%;
}
.pp-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pp-text {
  font-family: var(--font-serif);
  font-size: 13.5px;
  line-height: 1.75;
  padding: 9px 11px;
  border-radius: 7px;
  white-space: pre-wrap;
  word-break: break-word;
}
.pp-text.old {
  background: var(--surface-2);
  border: 1px solid var(--line);
  color: var(--ink-2);
  text-decoration: line-through;
  text-decoration-color: rgba(92, 85, 74, 0.35);
}
.pp-text.new {
  background: #fff;
  border: 1px solid var(--jade);
  box-shadow: inset 3px 0 0 var(--jade);
  color: var(--ink);
}
.pp-text.new.streaming {
  border-style: dashed;
}
.pp-text.new.streaming::after {
  content: '▍';
  color: var(--accent);
  margin-left: 1px;
}
.pp-adopt {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding-top: 6px;
  border-top: 1px dashed var(--line);
}
.pp-adopt .pp-hint {
  flex-basis: 100%;
}

/* 修改清单 */
.pp-body.list {
  padding: 10px 14px 12px;
  gap: 10px;
}
.pp-empty-list {
  padding: 14px 2px;
  color: var(--ink-2);
  font-size: 13px;
  line-height: 1.75;
}
.pp-empty-list p {
  margin: 0 0 6px;
}
.pp-empty-title {
  font-weight: 700;
  color: var(--ink);
}
.pp-list-hint {
  font-size: 11.5px;
  color: var(--ink-3);
}
.pe-item {
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fff;
  padding: 8px 10px 9px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pe-item.bad {
  border-color: var(--danger);
  background: var(--danger-soft);
}
.pe-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  color: var(--ink-3);
}
.pe-no {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent);
  display: grid;
  place-items: center;
  font-size: 11px;
  font-weight: 700;
  flex: none;
}
.pe-wc {
  flex: 1;
}
.pe-del {
  color: var(--danger);
}
.pe-block {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.pe-tag {
  font-size: 10.5px;
  letter-spacing: 0.06em;
  color: var(--ink-3);
}
.pe-tag.new {
  color: var(--jade);
}
.pe-text {
  font-family: var(--font-serif);
  font-size: 13px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}
.pe-text.old {
  color: var(--ink-2);
  background: var(--surface-2);
  border-radius: 5px;
  padding: 4px 7px;
}
.pe-text.new {
  color: var(--ink);
  border-left: 2px solid var(--jade);
  padding: 4px 7px;
  background: var(--jade-soft);
  border-radius: 0 5px 5px 0;
}
.pe-text.clamp {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.pe-expand {
  align-self: flex-start;
  font-size: 11.5px;
}

/* 错误条 / 底部应用栏 */
.pp-err {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  border-radius: 6px;
  padding: 6px 10px;
  font-size: 12px;
  line-height: 1.5;
}
.pp-err.inline {
  margin: 0 14px 8px;
}
.pp-apply-err {
  margin: 0 14px 8px;
  flex: none;
}
.pp-err .pp-link {
  color: var(--danger);
  font-weight: 700;
  text-decoration: underline;
}
.pp-applybar {
  flex: none;
  border-top: 1px solid var(--line);
  background: var(--surface-2);
  padding: 9px 14px 11px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pp-apply-note {
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.45;
}
.pp-apply-btn {
  width: 100%;
  font-size: 13px;
  line-height: 1.4;
  white-space: normal;
}
.pp-foot {
  padding: 7px 14px;
  border-top: 1px solid var(--line);
  font-size: 11px;
  color: var(--ink-3);
  background: var(--surface-2);
  flex: none;
}

@media (max-width: 1023px) {
  .pp-route {
    display: none;
  }
  .pp-sel-text {
    max-height: 60px;
  }
  .pp-body.rewrite {
    padding-bottom: 18px;
  }
}
</style>
