<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, type GenreLine, type Project, type TxtImportResult, type TxtPreviewResult } from '../api'

const props = defineProps<{ genreLines: GenreLine[] }>()
const emit = defineEmits<{ close: []; imported: [project: Project] }>()

const MAX_BYTES = 20 * 1024 * 1024

const fileInput = ref<HTMLInputElement | null>(null)
const fileName = ref('')
const contentB64 = ref('')
const previewing = ref(false)
const preview = ref<TxtPreviewResult | null>(null)
const previewErr = ref('')

const name = ref('')
const idea = ref('')
const selected = ref(props.genreLines[0]?.id ?? 'shuang-gan')
const submitting = ref(false)
const submitErr = ref('')
const dragging = ref(false)

const sizeText = computed(() => {
  const n = preview.value?.size ?? 0
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(2)} MB`
  return `${(n / 1024).toFixed(1)} KB`
})
const lineTag: Record<string, string> = {
  'shuang-gan': 'tag-accent',
  'zhi-gan': 'tag-jade',
  'qing-gan': 'tag-gold',
}
const canSubmit = computed(() => !!preview.value && !!contentB64.value && !!selected.value && !submitting.value)

function pickFile() {
  fileInput.value?.click()
}

function onFileChange(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  if (f) handleFile(f)
  ;(e.target as HTMLInputElement).value = ''
}

function onDrop(e: DragEvent) {
  dragging.value = false
  const f = e.dataTransfer?.files?.[0]
  if (f) handleFile(f)
}

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const fr = new FileReader()
    fr.onerror = () => reject(new Error('读取文件失败，请重试'))
    fr.onload = () => {
      const res = String(fr.result || '')
      const idx = res.indexOf(',')
      resolve(idx >= 0 ? res.slice(idx + 1) : res)
    }
    fr.readAsDataURL(file)
  })
}

async function handleFile(file: File) {
  previewErr.value = ''
  submitErr.value = ''
  preview.value = null
  contentB64.value = ''
  fileName.value = file.name
  if (!/\.(txt|md|text)$/i.test(file.name) && !file.type.startsWith('text/')) {
    previewErr.value = '只支持 TXT 旧稿（.txt）。如果是 Word / 其他格式，请先另存为 TXT。'
    return
  }
  if (file.size === 0) {
    previewErr.value = '这个文件是空的'
    return
  }
  if (file.size > MAX_BYTES) {
    previewErr.value = '文件超过 20 MB 上限，请拆分后再导入'
    return
  }
  previewing.value = true
  try {
    const b64 = await readBase64(file)
    contentB64.value = b64
    const pv = await api<TxtPreviewResult>('/projects/import-txt/preview', {
      method: 'POST',
      body: JSON.stringify({ filename: file.name, content_b64: b64 }),
    })
    preview.value = pv
    name.value = name.value.trim() || pv.suggest_name
  } catch (e) {
    contentB64.value = ''
    previewErr.value = (e as Error).message
  } finally {
    previewing.value = false
  }
}

async function submit() {
  if (!canSubmit.value || !preview.value) return
  submitErr.value = ''
  submitting.value = true
  try {
    const res = await api<TxtImportResult>('/projects/import-txt', {
      method: 'POST',
      body: JSON.stringify({ filename: fileName.value, content_b64: contentB64.value, name: name.value.trim(), genre_line: selected.value, idea: idea.value.trim() }),
    })
    emit('imported', res.project)
  } catch (e) {
    submitErr.value = (e as Error).message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal import-modal" role="dialog" aria-modal="true" aria-label="导入 TXT 旧稿">
      <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>

      <span class="eyebrow">导入旧稿</span>
      <h2 class="modal-title">把写了一半的稿子搬进来</h2>
      <p class="modal-sub">
        按「第 N 章 标题」自动切章，兼容糖糖写作等工具导出的 TXT；导入后作为新作品继续写，章节与字数会直接计入书架与全书导出。
      </p>

      <input ref="fileInput" class="file-input" type="file" accept=".txt,.md,text/plain" @change="onFileChange" />

      <div
        class="drop-zone"
        :class="{ dragging, has: !!preview }"
        role="button"
        tabindex="0"
        @click="pickFile"
        @keydown.enter="pickFile"
        @dragover.prevent="dragging = true"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <template v-if="previewing">正在读取并切分章节…</template>
        <template v-else-if="preview">
          <b class="dz-file">{{ preview.filename || fileName }}</b>
          <span class="dz-meta">
            {{ preview.encoding.toUpperCase() }} · {{ sizeText }} · 共 {{ preview.chapter_count }} 章 · 约 {{ preview.word_count }} 字
          </span>
          <span class="dz-again">点击或拖入其他 TXT 可重新选择</span>
        </template>
        <template v-else>
          <b>点击选择 TXT 文件，或把文件拖到这里</b>
          <span class="dz-meta">支持 UTF-8 / GBK(GB18030) / UTF-16 编码，单个文件不超过 20 MB</span>
        </template>
      </div>

      <div v-if="previewErr" class="error-text">{{ previewErr }}</div>

      <template v-if="preview">
        <div class="pv-block">
          <div class="pv-head">识别到的章节（{{ preview.chapter_count }} 章）</div>
          <ol class="pv-list">
            <li v-for="c in preview.chapters" :key="c.no">
              <span class="pv-no">第 {{ c.no }} 章</span>
              <span class="pv-title">{{ c.title }}</span>
              <span class="pv-words">{{ c.word_count }} 字</span>
            </li>
          </ol>
          <div v-if="preview.more_chapters" class="pv-more">… 还有 {{ preview.more_chapters }} 章未展示</div>
          <ul v-if="preview.warnings.length" class="pv-warn">
            <li v-for="(w, i) in preview.warnings.slice(0, 4)" :key="i">{{ w }}</li>
          </ul>
        </div>

        <label class="field-label" for="imp-name">书名</label>
        <input id="imp-name" v-model="name" class="input" maxlength="60" placeholder="给这本书起个名字" />

        <label class="field-label" for="imp-idea">
          一句话脑洞 <span class="opt">可留空 · 导入后会用来补全作品简介</span>
        </label>
        <textarea id="imp-idea" v-model="idea" class="textarea" rows="2" maxlength="2000" placeholder="例如：被逐出师门的杂役，要在宗门大比上给师兄洗冤。"></textarea>

        <label class="field-label">
          选一条线路 <span class="opt">决定后续续写时的门控下限与文风参考；三条线路独立，导入后可在工作台查看</span>
        </label>
        <div class="line-grid">
          <button
            v-for="line in genreLines"
            :key="line.id"
            type="button"
            class="line-card"
            :class="{ sel: selected === line.id }"
            @click="selected = line.id"
          >
            <b>{{ line.name }}</b>
            <span>{{ line.desc }}</span>
            <em :class="['tag', lineTag[line.id] || 'tag-gray']">长篇</em>
          </button>
        </div>

        <div v-if="submitErr" class="error-text">{{ submitErr }}</div>

        <div class="modal-foot">
          <span class="hint">导入后开书五环节与导入章节均标记为已确认，直接进入章节工作区；想接着写，点左栏「＋ 新增章节」加下一章。</span>
          <button type="button" class="btn btn-ghost" :disabled="submitting" @click="emit('close')">取消</button>
          <button type="button" class="btn btn-primary" :disabled="!canSubmit" @click="submit">
            {{ submitting ? '导入中…' : `导入 ${preview.chapter_count} 章 →` }}
          </button>
        </div>
      </template>

      <div v-else class="modal-foot">
        <span class="hint">切章规则：行首「第 1 章 / 第1章 / 第二章 / 序章 / 楔子 / 番外一」且标题不长于 40 字；开头不足一章的简介会忽略或存为「序章」。</span>
        <button type="button" class="btn btn-ghost" @click="emit('close')">取消</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.import-modal {
  width: min(680px, 100%);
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
.file-input {
  display: none;
}
.drop-zone {
  margin-top: 14px;
  padding: 18px 16px;
  border: 1.5px dashed var(--line-strong);
  border-radius: 12px;
  background: var(--surface-2);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s;
}
.drop-zone:hover,
.drop-zone:focus-visible {
  border-color: var(--accent);
  outline: none;
}
.drop-zone.dragging {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.drop-zone.has {
  align-items: flex-start;
  text-align: left;
  background: var(--surface);
  border-style: solid;
  border-color: var(--line);
}
.drop-zone b {
  font-size: 13.5px;
  font-weight: 600;
}
.dz-file {
  font-family: var(--font-serif);
  font-size: 15px !important;
  word-break: break-all;
}
.dz-meta {
  font-size: 12px;
  line-height: 1.6;
  color: var(--ink-2);
}
.dz-again {
  font-size: 11.5px;
  color: var(--ink-3);
}
.pv-block {
  margin-top: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px;
  background: var(--surface);
}
.pv-head {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-2);
  letter-spacing: 0.03em;
}
.pv-list {
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 16px;
}
.pv-list li {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 12.5px;
  line-height: 1.7;
  min-width: 0;
}
.pv-no {
  color: var(--ink-3);
  white-space: nowrap;
  font-size: 11.5px;
}
.pv-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pv-words {
  color: var(--ink-3);
  font-size: 11.5px;
  white-space: nowrap;
}
.pv-more {
  margin-top: 6px;
  font-size: 11.5px;
  color: var(--ink-3);
}
.pv-warn {
  margin: 8px 0 0;
  padding-left: 16px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--gold);
}
.line-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-top: 4px;
}
.line-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  text-align: left;
  padding: 12px 12px 10px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  cursor: pointer;
  transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
}
.line-card:hover {
  border-color: var(--line-strong);
}
.line-card.sel {
  border-color: var(--accent);
  background: #fffaf6;
  box-shadow: inset 0 0 0 1px var(--accent);
}
.line-card b {
  font-family: var(--font-serif);
  font-size: 15px;
  font-weight: 700;
}
.line-card span {
  font-size: 11.5px;
  line-height: 1.6;
  color: var(--ink-2);
  flex: 1;
}
.line-card em {
  font-style: normal;
}
@media (max-width: 620px) {
  .line-grid,
  .pv-list {
    grid-template-columns: 1fr;
  }
}
</style>
