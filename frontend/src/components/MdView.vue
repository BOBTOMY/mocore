<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'

/**
 * 轻量 Markdown 渲染器。
 * 同时支持「直接改」：把源文按顶层块切开，带原始行区间；
 * 原位编辑只替换命中块的 Markdown 行，其余字节不动。
 */
const props = withDefaults(
  defineProps<{
    content: string
    /** 直接改模式：可编辑块显示淡虚线轮廓，点击进入原位编辑 */
    editable?: boolean
    /** 当前正在原位编辑的块下标（由父组件控制，null 表示未编辑） */
    editIndex?: number | null
    saving?: boolean
    error?: string
  }>(),
  { editable: false, editIndex: null, saving: false, error: '' },
)

const emit = defineEmits<{
  (e: 'update:editIndex', value: number | null): void
  (e: 'commit', payload: { startLine: number; endLine: number; text: string }): void
  (e: 'cancel'): void
}>()

interface Block {
  type: 'h1' | 'h2' | 'h3' | 'p' | 'li' | 'quote' | 'table'
  html?: string
  rows?: string[][]
  /** 原始 Markdown 行区间（0-based，含首尾行） */
  startLine: number
  endLine: number
  /** 可原位编辑的块类型 */
  editKind?: 'p' | 'li' | 'quote'
  /** 进入编辑框的文本（不含列表 / 引用前缀） */
  editText?: string
  /** 保存时保留的前缀，例如 "- " / "> " / "1. " */
  prefix?: string
}

function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function inline(s: string): string {
  return esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
}

function splitRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim())
}

const blocks = computed<Block[]>(() => {
  const out: Block[] = []
  let para: string[] = []
  let paraStart = -1
  const flush = () => {
    if (para.length) {
      // 保留单换行：规划类产物常按「一行一章 / 一行一条」书写
      out.push({
        type: 'p',
        html: para.map((l) => inline(l)).join('<br>'),
        startLine: paraStart,
        endLine: paraStart + para.length - 1,
        editKind: 'p',
        editText: para.join('\n'),
      })
      para = []
      paraStart = -1
    }
  }
  const lines = (props.content || '').split('\n')
  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].trim()
    if (!t) {
      flush()
      continue
    }
    let m: RegExpExecArray | null
    if ((m = /^#\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h1', html: inline(m[1]), startLine: i, endLine: i })
    } else if ((m = /^##\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h2', html: inline(m[1]), startLine: i, endLine: i })
    } else if ((m = /^###\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h3', html: inline(m[1]), startLine: i, endLine: i })
    } else if ((m = /^[-*]\s+(.*)$/.exec(t))) {
      flush()
      const body = m[1]
      out.push({
        type: 'li',
        html: inline(body),
        startLine: i,
        endLine: i,
        editKind: 'li',
        editText: body,
        prefix: t.slice(0, t.length - body.length),
      })
    } else if ((m = /^>\s?(.*)$/.exec(t))) {
      flush()
      const body = m[1]
      out.push({
        type: 'quote',
        html: inline(body),
        startLine: i,
        endLine: i,
        editKind: 'quote',
        editText: body,
        prefix: t.startsWith('> ') ? '> ' : '>',
      })
    } else if (/^\d+\.\s+/.test(t)) {
      flush()
      // 保持旧渲染行为：有序列表整行渲染（前缀随正文一起编辑）
      out.push({ type: 'li', html: inline(t), startLine: i, endLine: i, editKind: 'li', editText: t, prefix: '' })
    } else if (t.startsWith('|') && t.length > 1) {
      // Markdown 表格：连续的 | 行合并成一张表，`|---|` 分隔行丢掉
      flush()
      const rows: string[][] = []
      let j = i
      while (j < lines.length && lines[j].trim().startsWith('|')) {
        const raw = lines[j].trim()
        if (!/^\|?[\s:|-]+\|?$/.test(raw)) rows.push(splitRow(raw).map((c) => inline(c)))
        j++
      }
      if (rows.length) out.push({ type: 'table', rows, startLine: i, endLine: j - 1 })
      i = j - 1
    } else {
      if (!para.length) paraStart = i
      para.push(t)
    }
  }
  flush()
  return out
})

function isEditable(b: Block | undefined): boolean {
  return !!b?.editKind
}

/* ------------------------------------------------------------ 原位编辑 */

const rootEl = ref<HTMLElement | null>(null)
const editText = ref('')
const originalText = ref('')
const copied = ref(false)
let pendingSelectionText = ''
let viewportGuardOn = false

/** 保证编辑框位于可视区内（手机软键盘弹起时用 visualViewport 计算真实可视底边） */
function ensureEditorVisible() {
  const el = rootEl.value?.querySelector<HTMLTextAreaElement>('.md-inline-textarea')
  if (!el) return
  const vv = window.visualViewport
  const viewTop = vv ? vv.offsetTop : 0
  const viewBottom = vv ? vv.offsetTop + vv.height : window.innerHeight
  const rect = el.getBoundingClientRect()
  if (rect.bottom > viewBottom - 16) {
    window.scrollBy({ top: rect.bottom - (viewBottom - 16) + 12, behavior: 'smooth' })
  } else if (rect.top < viewTop + 12) {
    window.scrollBy({ top: rect.top - (viewTop + 12) - 12, behavior: 'smooth' })
  }
}

function attachViewportGuard() {
  if (viewportGuardOn) return
  viewportGuardOn = true
  window.visualViewport?.addEventListener('resize', ensureEditorVisible)
  window.visualViewport?.addEventListener('scroll', ensureEditorVisible)
}

function detachViewportGuard() {
  if (!viewportGuardOn) return
  viewportGuardOn = false
  window.visualViewport?.removeEventListener('resize', ensureEditorVisible)
  window.visualViewport?.removeEventListener('scroll', ensureEditorVisible)
}

onBeforeUnmount(detachViewportGuard)

function currentBlock(): Block | undefined {
  const idx = props.editIndex
  return idx === null || idx === undefined ? undefined : blocks.value[idx]
}

function resizeEditor(el?: HTMLTextAreaElement | null) {
  const ta = el ?? rootEl.value?.querySelector<HTMLTextAreaElement>('.md-inline-textarea')
  if (!ta) return
  ta.style.height = 'auto'
  ta.style.height = `${Math.max(ta.scrollHeight, 46)}px`
}

function onInput() {
  copied.value = false
  resizeEditor()
}

function onBlockClick(e: MouseEvent, i: number) {
  if (!props.editable || props.saving) return
  if (props.editIndex !== null && props.editIndex !== undefined) return
  const b = blocks.value[i]
  if (!isEditable(b)) return
  // 拖选文字时不误触进入编辑
  const sel = window.getSelection()
  if (sel && !sel.isCollapsed && sel.toString().trim()) return
  e.preventDefault()
  pendingSelectionText = ''
  emit('update:editIndex', i)
}

watch(
  () => props.editIndex,
  async (idx) => {
    copied.value = false
    if (idx === null || idx === undefined) {
      editText.value = ''
      originalText.value = ''
      detachViewportGuard()
      return
    }
    const b = blocks.value[idx]
    if (!b || !isEditable(b)) {
      emit('update:editIndex', null)
      return
    }
    attachViewportGuard()
    editText.value = b.editText ?? ''
    originalText.value = editText.value
    const pre = pendingSelectionText
    pendingSelectionText = ''
    await nextTick()
    const el = rootEl.value?.querySelector<HTMLTextAreaElement>('.md-inline-textarea')
    if (!el) return
    el.focus({ preventScroll: true })
    resizeEditor(el)
    if (pre) {
      const pos = editText.value.indexOf(pre)
      if (pos >= 0) el.setSelectionRange(pos, pos + pre.length)
      else el.setSelectionRange(editText.value.length, editText.value.length)
    } else {
      el.setSelectionRange(editText.value.length, editText.value.length)
    }
    ensureEditorVisible()
    window.requestAnimationFrame(ensureEditorVisible)
    window.setTimeout(ensureEditorVisible, 280)
  },
  { immediate: true },
)

function buildCommit(mergePrev = false): { startLine: number; endLine: number; text: string } | null {
  const idx = props.editIndex
  if (idx === null || idx === undefined) return null
  const b = blocks.value[idx]
  if (!b) return null
  let text = b.editKind === 'p' ? editText.value : editText.value.trim() ? `${b.prefix ?? ''}${editText.value}` : ''
  const endLine = b.endLine
  let startLine = b.startLine
  if (mergePrev && b.editKind === 'p') {
    const prev = blocks.value[idx - 1]
    if (prev?.editKind === 'p') {
      startLine = prev.startLine
      text = (prev.editText ?? '') + editText.value
    }
  }
  return { startLine, endLine, text }
}

function save(mergePrev = false) {
  if (props.saving) return
  const b = currentBlock()
  if (!b) return
  if (!mergePrev && editText.value === originalText.value) {
    cancel()
    return
  }
  const payload = buildCommit(mergePrev)
  if (payload) emit('commit', payload)
}

function cancel() {
  if (props.saving) return
  emit('cancel')
}

function onBlur() {
  if (props.saving) return
  save()
}

function onKeydown(e: KeyboardEvent) {
  if (e.isComposing || e.keyCode === 229) return
  if (e.key === 'Escape') {
    e.preventDefault()
    cancel()
    return
  }
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
    e.preventDefault()
    save()
    return
  }
  if (e.key === 'Enter' && !e.shiftKey) {
    // Enter 另起一段：写入空行，保存后由解析器拆成两个段落；Shift+Enter 才是段内换行
    e.preventDefault()
    const ta = e.target as HTMLTextAreaElement
    const start = ta.selectionStart
    const end = ta.selectionEnd
    const v = editText.value
    editText.value = v.slice(0, start) + '\n\n' + v.slice(end)
    nextTick(() => {
      ta.selectionStart = ta.selectionEnd = start + 2
      ta.scrollTop = ta.scrollHeight
      resizeEditor(ta)
    })
    return
  }
  if (e.key === 'Backspace' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) {
    const ta = e.target as HTMLTextAreaElement
    if (ta.selectionStart !== 0 || ta.selectionEnd !== 0) return
    const idx = props.editIndex
    if (idx === null || idx === undefined) return
    const b = blocks.value[idx]
    const prev = blocks.value[idx - 1]
    if (b?.editKind === 'p' && prev?.editKind === 'p') {
      // 段首 Backspace：并入上一段
      e.preventDefault()
      save(true)
    }
  }
}

async function copyDraft() {
  const ta = rootEl.value?.querySelector<HTMLTextAreaElement>('.md-inline-textarea')
  try {
    await navigator.clipboard.writeText(editText.value)
  } catch {
    if (ta) {
      ta.focus()
      ta.select()
      document.execCommand('copy')
      ta.setSelectionRange(editText.value.length, editText.value.length)
    }
  }
  copied.value = true
  window.setTimeout(() => {
    copied.value = false
  }, 1600)
}

/** 选区工具条的「直接改」入口：找到选区所在块；跨块 / 非可编辑块返回 false，由父组件退化为编辑全文 */
function beginDirectEditFromSelection(text?: string): boolean {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.rangeCount) return false
  const range = sel.getRangeAt(0)
  const startNode = range.startContainer
  const endNode = range.endContainer
  const startEl = startNode.nodeType === Node.ELEMENT_NODE ? (startNode as Element) : startNode.parentElement
  const endEl = endNode.nodeType === Node.ELEMENT_NODE ? (endNode as Element) : endNode.parentElement
  const startBlockEl = startEl?.closest('[data-block-index]') as HTMLElement | null
  const endBlockEl = endEl?.closest('[data-block-index]') as HTMLElement | null
  if (!startBlockEl || !endBlockEl || startBlockEl !== endBlockEl) return false
  const i = Number(startBlockEl.dataset.blockIndex)
  if (!Number.isInteger(i) || i < 0 || i >= blocks.value.length) return false
  if (!isEditable(blocks.value[i])) return false
  pendingSelectionText = (text || sel.toString()).trim()
  emit('update:editIndex', i)
  return true
}

defineExpose({ beginDirectEditFromSelection })
</script>

<template>
  <div ref="rootEl" class="md-view" :class="{ 'md-view-editable': editable }">
    <template v-for="(b, i) in blocks" :key="`${i}-${b.startLine}`">
      <div v-if="editIndex === i" class="md-inline-editor" :data-block-index="i">
        <textarea
          v-model="editText"
          class="md-inline-textarea"
          rows="2"
          spellcheck="false"
          :disabled="saving"
          aria-label="原位编辑段落"
          @input="onInput"
          @keydown="onKeydown"
          @blur="onBlur"
        ></textarea>
        <div class="md-inline-bar">
          <span v-if="error" class="md-inline-error">{{ error }}</span>
          <span v-else class="md-inline-hint">Enter 另起一段 · Shift+Enter 段内换行</span>
          <button v-if="error" type="button" class="md-inline-btn" @pointerdown.prevent @mousedown.prevent @click="copyDraft">
            {{ copied ? '已复制' : '复制' }}
          </button>
          <button type="button" class="md-inline-btn" :disabled="saving" @pointerdown.prevent @mousedown.prevent @click="cancel">取消</button>
          <button type="button" class="md-inline-btn primary" :disabled="saving" @pointerdown.prevent @mousedown.prevent @click="save()">
            {{ saving ? '保存中…' : '保存' }}
            <kbd>⌘↵</kbd>
          </button>
        </div>
      </div>
      <template v-else>
        <h2 v-if="b.type === 'h1'" class="md-h1" :data-block-index="i" v-html="b.html"></h2>
        <h3 v-else-if="b.type === 'h2'" class="md-h2" :data-block-index="i" v-html="b.html"></h3>
        <h4 v-else-if="b.type === 'h3'" class="md-h3" :data-block-index="i" v-html="b.html"></h4>
        <div
          v-else-if="b.type === 'li'"
          class="md-li"
          :class="{ 'md-edit-target': editable }"
          :data-block-index="i"
          @click="onBlockClick($event, i)"
        >
          <span class="md-dot">•</span><span v-html="b.html"></span>
        </div>
        <blockquote
          v-else-if="b.type === 'quote'"
          class="md-quote"
          :class="{ 'md-edit-target': editable }"
          :data-block-index="i"
          v-html="b.html"
          @click="onBlockClick($event, i)"
        ></blockquote>
        <div v-else-if="b.type === 'table'" class="md-table-wrap" :data-block-index="i">
          <table class="md-table">
            <thead v-if="b.rows && b.rows.length > 1">
              <tr>
                <th v-for="(c, ci) in b.rows[0]" :key="ci" v-html="c"></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(r, ri) in (b.rows || []).slice(b.rows && b.rows.length > 1 ? 1 : 0)" :key="ri">
                <td v-for="(c, ci) in r" :key="ci" v-html="c"></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p
          v-else
          class="md-p"
          :class="{ 'md-edit-target': editable }"
          :data-block-index="i"
          v-html="b.html"
          @click="onBlockClick($event, i)"
        ></p>
      </template>
    </template>
  </div>
</template>

<style scoped>
.md-view {
  font-size: 14.5px;
  line-height: 1.85;
  color: var(--ink);
}
.md-h1 {
  font-family: var(--font-serif);
  font-size: 21px;
  margin: 0 0 10px;
  letter-spacing: 0.01em;
}
.md-h2 {
  font-family: var(--font-serif);
  font-size: 16px;
  margin: 20px 0 6px;
  padding-left: 10px;
  border-left: 3px solid var(--accent);
  line-height: 1.4;
}
.md-h3 {
  font-family: var(--font-serif);
  font-size: 14.5px;
  margin: 14px 0 4px;
}
.md-p {
  margin: 6px 0;
}
.md-li {
  display: flex;
  gap: 8px;
  margin: 4px 0;
}
.md-dot {
  color: var(--accent);
  flex: none;
  line-height: 1.85;
}
.md-quote {
  margin: 8px 0;
  padding: 6px 12px;
  border-left: 3px solid var(--line-strong);
  color: var(--ink-2);
  background: var(--surface-2);
  border-radius: 0 6px 6px 0;
}
.md-table-wrap {
  margin: 10px 0 12px;
  overflow-x: auto;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.md-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  line-height: 1.6;
}
.md-table th {
  text-align: left;
  font-weight: 600;
  color: var(--ink-2);
  background: var(--surface-2);
  padding: 8px 12px;
  white-space: nowrap;
  border-bottom: 1px solid var(--line);
}
.md-table td {
  padding: 8px 12px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
}
.md-table tbody tr:last-child td {
  border-bottom: 0;
}
.md-view :deep(code) {
  font-family: var(--font-mono);
  font-size: 12.5px;
  background: var(--surface-2);
  padding: 1px 5px;
  border-radius: 4px;
}
.md-view :deep(strong) {
  font-weight: 600;
}

/* 直接改：淡虚线轮廓 + 悬停小铅笔（手机不显示铅笔，点按段落即可） */
.md-view-editable .md-edit-target {
  position: relative;
  border-radius: 6px;
  cursor: text;
  outline: 1px dashed var(--line);
  outline-offset: 4px;
  transition:
    background 0.12s ease,
    outline-color 0.12s ease;
}
.md-view-editable .md-edit-target:hover {
  background: color-mix(in srgb, var(--accent) 5%, transparent);
  outline-color: var(--line-strong);
}
.md-view-editable .md-edit-target::after {
  content: '✎';
  position: absolute;
  right: -24px;
  top: 2px;
  font-size: 12px;
  line-height: 1;
  color: var(--accent);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.12s ease;
}
.md-view-editable .md-edit-target:hover::after {
  opacity: 0.9;
}

/* 原位编辑框：同字体同字号同宽度，原地撑高，不弹窗、不跳底部 */
.md-inline-editor {
  margin: 8px 0;
}
.md-inline-textarea {
  display: block;
  width: 100%;
  box-sizing: border-box;
  min-height: 46px;
  resize: none;
  overflow: hidden;
  border: 1.5px solid var(--accent);
  border-radius: 8px;
  background: var(--surface);
  color: var(--ink);
  padding: 8px 10px;
  font-family: inherit;
  font-size: 14.5px;
  line-height: 1.85;
  outline: none;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 12%, transparent);
}
.md-inline-textarea:disabled {
  opacity: 0.82;
}
.md-inline-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  margin-top: 6px;
}
.md-inline-hint {
  flex: 1;
  min-width: 140px;
  font-size: 11.5px;
  color: var(--ink-3);
}
.md-inline-error {
  flex: 1;
  min-width: 140px;
  font-size: 12px;
  color: var(--danger);
  line-height: 1.5;
}
.md-inline-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--line-strong);
  border-radius: 7px;
  background: var(--surface);
  color: var(--ink-2);
  font-size: 12.5px;
  cursor: pointer;
  white-space: nowrap;
}
.md-inline-btn:hover:not(:disabled) {
  border-color: var(--ink-3);
  color: var(--ink);
}
.md-inline-btn:disabled {
  opacity: 0.55;
  cursor: default;
}
.md-inline-btn.primary {
  border-color: var(--accent);
  background: var(--accent);
  color: #fff;
  font-weight: 600;
}
.md-inline-btn.primary:hover:not(:disabled) {
  background: #a83a24;
  color: #fff;
}
.md-inline-btn kbd {
  font-family: var(--font-mono);
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.18);
}

@media (max-width: 1023px) {
  .md-view-editable .md-edit-target::after {
    display: none;
  }
  .md-inline-textarea {
    font-size: 16px;
    line-height: 1.75;
  }
  .md-inline-btn kbd {
    display: none;
  }
  .md-inline-btn {
    height: 32px;
    padding: 0 12px;
    font-size: 13px;
  }
}
</style>
