<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, streamSSE, type PolishApplied, type PolishMeta } from '../api'
import MdView from './MdView.vue'

/**
 * 局部打磨抽屉：针对正文里选中的一段文字
 * - 讨论：多轮流式问答，只聊选中的片段；可把某条建议一键带入「改写」
 * - 改写：只让模型输出替换片段，流式预览「原文 vs 改写」；确认后应用回正文（只替换这一处，版本号 +1）
 */
const props = defineProps<{
  projectId: string
  target: 'stage' | 'chapter'
  stage: string
  chapterNo?: number | null
  stageName: string
  selectedText: string
  baseRev: number
  initialMode?: 'discuss' | 'rewrite'
  discussModel?: string
  rewriteModel?: string
}>()
const emit = defineEmits<{
  (e: 'close'): void
  (e: 'applied', result: PolishApplied): void
}>()

type Mode = 'discuss' | 'rewrite'
interface ChatMsg {
  role: 'user' | 'assistant'
  content: string
}

const mode = ref<Mode>(props.initialMode === 'rewrite' ? 'rewrite' : 'discuss')
const selCount = computed(() => props.selectedText.replace(/\s+/g, '').length)

/* ---------------------------------------------------------------- 讨论 */
const chat = ref<ChatMsg[]>([])
const question = ref('')
const asking = ref(false)
const askErr = ref('')
const askThinking = ref(0)
const askMeta = ref<PolishMeta | null>(null)
const chatBodyEl = ref<HTMLElement | null>(null)
let askCtrl: AbortController | null = null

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
  if (!q || asking.value) return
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
    askCtrl = null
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

function useSuggestion(text: string) {
  reference.value = text.trim()
  instruction.value = '按这条讨论建议改写：' + text.trim().slice(0, 300)
  mode.value = 'rewrite'
  rewriteErr.value = ''
}

function useChip(chip: string) {
  question.value = chip
}

/* ---------------------------------------------------------------- 改写 */
const QUICK = ['更紧凑，删掉多余的字', '更口语化、更有画面感', '加强冲突和爽感', '补充动作与细节', '润色文笔，去掉翻译腔', '再扩写一些']
const instruction = ref('')
const reference = ref('')
const rewriting = ref(false)
const rewriteErr = ref('')
const rewriteThinking = ref(0)
const rewriteMeta = ref<PolishMeta | null>(null)
const streamDraft = ref('')
const rewritten = ref('')
let rwCtrl: AbortController | null = null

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
  if (rewriting.value) return
  rewriting.value = true
  rewriteErr.value = ''
  applyErr.value = ''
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
    rwCtrl = null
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
  runRewrite()
}

/* ---------------------------------------------------------------- 应用 */
const applying = ref(false)
const applyErr = ref('')

async function applyRewrite() {
  if (!rewritten.value.trim() || applying.value) return
  applying.value = true
  applyErr.value = ''
  try {
    const res = await api<PolishApplied>(`/projects/${props.projectId}/polish/apply`, {
      method: 'POST',
      body: JSON.stringify({ ...targetPayload(), revised_text: rewritten.value, base_rev: props.baseRev }),
    })
    emit('applied', res)
  } catch (e) {
    applyErr.value = (e as Error).message
  } finally {
    applying.value = false
  }
}

/* ---------------------------------------------------------------- 其他 */
const busy = computed(() => asking.value || rewriting.value || applying.value)
function close() {
  if (busy.value) return
  emit('close')
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape' && !busy.value) close()
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  askCtrl?.abort()
  rwCtrl?.abort()
})
</script>

<template>
  <Teleport to="body">
    <div class="polish-overlay" @click.self="close">
      <aside class="polish-drawer" role="dialog" aria-modal="true" aria-label="局部打磨">
        <header class="pd-head">
          <div class="pd-title">
            <span class="pd-tag">局部打磨</span>
            <h3>{{ stageName }} · 第 {{ baseRev }} 版</h3>
          </div>
          <button class="pd-x" title="关闭" aria-label="关闭" :disabled="busy" @click="close">✕</button>
        </header>

        <section class="pd-sel" aria-label="选中的片段">
          <div class="pd-sel-label">选中片段 · {{ selCount }} 字</div>
          <blockquote class="pd-sel-text">{{ selectedText }}</blockquote>
        </section>

        <nav class="pd-tabs" role="tablist">
          <button role="tab" :aria-selected="mode === 'discuss'" :class="{ on: mode === 'discuss' }" @click="mode = 'discuss'">
            💬 讨论
          </button>
          <button role="tab" :aria-selected="mode === 'rewrite'" :class="{ on: mode === 'rewrite' }" @click="mode = 'rewrite'">
            ✏️ 局部改写
          </button>
          <span class="pd-route">
            <template v-if="mode === 'discuss'">模型：{{ discussModel || '按「审查」环节路由' }}</template>
            <template v-else>模型：{{ rewriteModel || '按「定稿」环节路由' }}</template>
          </span>
        </nav>

        <!-- 讨论 -->
        <div v-if="mode === 'discuss'" class="pd-body discuss">
          <div ref="chatBodyEl" class="pd-chat">
            <div v-if="!chat.length" class="pd-empty">
              <p>针对选中的这段文字提问、聊改法，不会改动正文。</p>
              <p class="pd-empty-sub">想好怎么改了，可以让它「按这条建议改写」，也可以直接切到「局部改写」。</p>
              <div class="pd-chips">
                <button v-for="c in ASK_CHIPS" :key="c" class="pd-chip" :disabled="asking" @click="useChip(c)">{{ c }}</button>
              </div>
            </div>
            <template v-for="(m, i) in chat" :key="i">
              <div v-if="m.role === 'user'" class="msg user">
                <div class="bubble">{{ m.content }}</div>
              </div>
              <div v-else class="msg assistant">
                <div class="bubble">
                  <div v-if="!m.content && asking" class="pd-wait">
                    <span class="pd-dots"><i></i><i></i><i></i></span>
                    {{ askThinking ? `模型思考中（已思考 ${askThinking} 字）…` : '正在组织回答…' }}
                  </div>
                  <MdView v-else :content="m.content" />
                </div>
                <div v-if="m.content && !asking && askErr === ''" class="msg-actions">
                  <button class="btn btn-ghost btn-sm" @click="useSuggestion(m.content)">按这条建议改写 →</button>
                </div>
              </div>
            </template>
            <div v-if="askErr" class="pd-err">
              <span>{{ askErr }}</span>
              <router-link v-if="/模型|Key|路由/.test(askErr)" to="/settings/models" class="link-btn" @click="close">去配置模型 →</router-link>
            </div>
          </div>
          <div class="pd-input">
            <textarea
              v-model="question"
              class="textarea"
              rows="2"
              placeholder="比如：这段打脸的爽感够不够？怎么改更带劲？（Enter 发送，Shift+Enter 换行）"
              :disabled="asking"
              @keydown.enter.exact.prevent="ask"
            ></textarea>
            <div class="pd-input-foot">
              <span class="pd-hint">讨论会带上选中的片段和当前正文上下文，多轮连续对话</span>
              <button v-if="asking" class="btn btn-ghost btn-sm" @click="stopAsk">■ 停止</button>
              <button v-else class="btn btn-primary btn-sm" :disabled="!question.trim()" @click="ask">发送</button>
            </div>
          </div>
        </div>

        <!-- 局部改写 -->
        <div v-else class="pd-body rewrite">
          <div class="pd-form">
            <div class="pd-label">改写要求</div>
            <textarea
              v-model="instruction"
              class="textarea"
              rows="2"
              placeholder="比如：更口语化，压缩到 80 字以内，突出打脸后的反差"
              :disabled="rewriting"
            ></textarea>
            <div class="pd-chips">
              <button v-for="q in QUICK" :key="q" class="pd-chip" :disabled="rewriting" @click="addQuick(q)">{{ q }}</button>
            </div>
            <div v-if="reference" class="pd-ref">
              <div class="pd-ref-head">
                <span>已附带讨论结论作为参考</span>
                <button class="pd-link" @click="reference = ''">移除</button>
              </div>
              <div class="pd-ref-text">{{ reference.length > 140 ? reference.slice(0, 140) + '…' : reference }}</div>
            </div>
            <div class="pd-generate">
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
              <span class="pd-hint">只让模型重写选中片段；生成后先看对照，点「应用」才会改动正文</span>
            </div>
          </div>

          <div v-if="rewriteErr" class="pd-err">
            <span>{{ rewriteErr }}</span>
            <router-link v-if="/模型|Key|路由/.test(rewriteErr)" to="/settings/models" class="link-btn" @click="close">去配置模型 →</router-link>
          </div>

          <div v-if="rewriting || previewText" class="pd-result">
            <div class="pd-col">
              <div class="pd-label">原文</div>
              <div class="pd-text old">{{ selectedText }}</div>
            </div>
            <div class="pd-col">
              <div class="pd-label">
                改写后
                <span v-if="previewText" class="pd-wc">{{ deltaWc }} 字（原文 {{ selCount }} 字）</span>
                <span v-if="rewriting" class="pd-wc">生成中…</span>
              </div>
              <div v-if="rewriting && !previewText" class="pd-text waiting">
                <span class="pd-dots"><i></i><i></i><i></i></span>
                {{ rewriteThinking ? `模型思考中（已思考 ${rewriteThinking} 字）…` : '正在生成改写…' }}
              </div>
              <div v-else class="pd-text new" :class="{ streaming: rewriting }">{{ previewText }}</div>
            </div>
          </div>

          <div v-if="applyErr" class="pd-err">
            <span>{{ applyErr }}</span>
            <button class="pd-link" @click="applyErr = ''">知道了</button>
          </div>

          <div v-if="rewritten && !rewriting" class="pd-apply">
            <button class="btn btn-primary" :disabled="applying" @click="applyRewrite">
              {{ applying ? '应用中…' : `✓ 应用到正文（第 ${baseRev} 版 → 第 ${baseRev + 1} 版）` }}
            </button>
            <button class="btn btn-ghost btn-sm" :disabled="applying" @click="regenerate">重新生成</button>
            <span class="pd-hint">只替换选中的这一处；应用后重过门控、版本号 +1，可在「快照」里回滚</span>
          </div>
        </div>

        <footer class="pd-foot">讨论与改写只读取当前产物；点「应用」前不会改动正文。</footer>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.polish-overlay {
  position: fixed;
  inset: 0;
  z-index: 80;
  background: rgba(31, 29, 26, 0.36);
  display: flex;
  justify-content: flex-end;
}
.polish-drawer {
  width: min(520px, 100vw);
  height: 100%;
  background: var(--surface);
  border-left: 1px solid var(--line-strong);
  box-shadow: -8px 0 30px rgba(31, 29, 26, 0.16);
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.pd-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 16px 10px;
  border-bottom: 1px solid var(--line);
}
.pd-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.pd-title h3 {
  font-size: 16px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.pd-tag {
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
.pd-x {
  flex: none;
  border: none;
  background: transparent;
  cursor: pointer;
  color: var(--ink-3);
  font-size: 16px;
  padding: 4px 8px;
  border-radius: 6px;
}
.pd-x:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--ink);
}
.pd-x:disabled {
  opacity: 0.4;
  cursor: default;
}
.pd-sel {
  margin: 10px 16px 0;
  padding: 8px 10px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-left: 3px solid var(--accent);
  border-radius: 6px;
}
.pd-sel-label {
  font-size: 11px;
  color: var(--ink-3);
  margin-bottom: 2px;
  letter-spacing: 0.04em;
}
.pd-sel-text {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink);
  max-height: 96px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}
.pd-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 10px 16px 0;
  border-bottom: 1px solid var(--line);
}
.pd-tabs button {
  border: none;
  background: transparent;
  cursor: pointer;
  padding: 6px 12px 8px;
  font-size: 13px;
  color: var(--ink-2);
  border-bottom: 2px solid transparent;
  margin-bottom: -1px;
}
.pd-tabs button.on {
  color: var(--accent);
  font-weight: 700;
  border-bottom-color: var(--accent);
}
.pd-route {
  margin-left: auto;
  font-size: 11px;
  color: var(--ink-3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 180px;
}
.pd-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: auto;
}
.pd-body.discuss {
  overflow: hidden;
}
.pd-chat {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pd-empty {
  color: var(--ink-2);
  font-size: 13px;
  padding: 6px 0;
}
.pd-empty p {
  margin: 0 0 6px;
}
.pd-empty-sub {
  color: var(--ink-3);
  font-size: 12px;
}
.pd-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.pd-chip {
  border: 1px solid var(--line-strong);
  background: var(--surface);
  color: var(--ink-2);
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
  line-height: 1.5;
}
.pd-chip:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--accent);
}
.pd-chip:disabled {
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
  max-width: 92%;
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
.pd-wait,
.pd-text.waiting {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-3);
  font-size: 12px;
}
.pd-dots {
  display: inline-flex;
  gap: 3px;
  align-items: center;
}
.pd-dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--accent);
  opacity: 0.35;
  animation: pd-blink 1.1s infinite ease-in-out;
}
.pd-dots i:nth-child(2) {
  animation-delay: 0.18s;
}
.pd-dots i:nth-child(3) {
  animation-delay: 0.36s;
}
@keyframes pd-blink {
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
.pd-input {
  border-top: 1px solid var(--line);
  padding: 10px 16px 12px;
  background: var(--surface);
}
.pd-input textarea {
  resize: vertical;
  min-height: 58px;
}
.pd-input-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.pd-hint {
  flex: 1;
  font-size: 11px;
  color: var(--ink-3);
  line-height: 1.45;
}
.pd-body.rewrite {
  padding: 12px 16px 14px;
  gap: 10px;
}
.pd-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--ink-2);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.pd-wc {
  font-weight: 400;
  color: var(--ink-3);
  font-size: 11px;
}
.pd-form textarea {
  resize: vertical;
  min-height: 58px;
}
.pd-ref {
  margin-top: 8px;
  padding: 6px 9px;
  border: 1px dashed var(--line-strong);
  border-radius: 6px;
  background: var(--surface-2);
  font-size: 12px;
}
.pd-ref-head {
  display: flex;
  justify-content: space-between;
  color: var(--ink-2);
  margin-bottom: 2px;
}
.pd-ref-text {
  color: var(--ink-3);
  line-height: 1.5;
}
.pd-link {
  border: none;
  background: transparent;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
  padding: 0 2px;
}
.pd-generate {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
}
.pd-generate .btn {
  flex: none;
}
.pd-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pd-text {
  font-family: var(--font-serif);
  font-size: 13.5px;
  line-height: 1.75;
  padding: 9px 11px;
  border-radius: 7px;
  white-space: pre-wrap;
  word-break: break-word;
}
.pd-text.old {
  background: var(--surface-2);
  border: 1px solid var(--line);
  color: var(--ink-2);
  text-decoration: line-through;
  text-decoration-color: rgba(92, 85, 74, 0.35);
}
.pd-text.new {
  background: #fff;
  border: 1px solid var(--jade);
  box-shadow: inset 3px 0 0 var(--jade);
  color: var(--ink);
}
.pd-text.new.streaming {
  border-style: dashed;
}
.pd-text.new.streaming::after {
  content: '▍';
  color: var(--accent);
  margin-left: 1px;
}
.pd-apply {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding-top: 4px;
  border-top: 1px dashed var(--line);
}
.pd-apply .pd-hint {
  flex-basis: 100%;
}
.pd-err {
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
.pd-err .link-btn {
  color: var(--danger);
  font-weight: 700;
  text-decoration: underline;
}
.pd-foot {
  padding: 7px 16px;
  border-top: 1px solid var(--line);
  font-size: 11px;
  color: var(--ink-3);
  background: var(--surface-2);
}
@media (max-width: 720px) {
  .polish-overlay {
    align-items: flex-end;
  }
  .polish-drawer {
    width: 100vw;
    height: 90vh;
    border-left: none;
    border-top: 1px solid var(--line-strong);
    border-radius: 14px 14px 0 0;
  }
  .pd-route {
    display: none;
  }
  .pd-sel-text {
    max-height: 64px;
  }
}
</style>
