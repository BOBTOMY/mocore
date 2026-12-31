<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, type StorageInfo } from '../api'

const emit = defineEmits<{ close: []; updated: [info: StorageInfo] }>()

const info = ref<StorageInfo | null>(null)
const booksDir = ref('')
const error = ref('')
const saved = ref(false)
const saving = ref(false)
const loading = ref(true)

function fmtBytes(n: number): string {
  if (!Number.isFinite(n)) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let v = n
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i += 1
  }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${units[i]}`
}

async function load() {
  loading.value = true
  try {
    info.value = await api<StorageInfo>('/settings/storage')
    booksDir.value = info.value.books_dir
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

async function save() {
  error.value = ''
  saved.value = false
  if (!booksDir.value.trim()) {
    error.value = '请填写书稿目录'
    return
  }
  saving.value = true
  try {
    info.value = await api<StorageInfo>('/settings/storage', {
      method: 'PUT',
      body: JSON.stringify({ books_dir: booksDir.value.trim() }),
    })
    booksDir.value = info.value.books_dir
    saved.value = true
    emit('updated', info.value)
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal" role="dialog" aria-modal="true" aria-label="存储与书稿目录">
      <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>
      <span class="eyebrow">存储与同步</span>
      <h2 class="modal-title">书稿放在哪里</h2>
      <p class="modal-sub">书稿是纯文本（Markdown / YAML / JSONL），放在你自己的目录里，随时可备份、可迁移。</p>

      <div v-if="loading" class="loading">读取中…</div>

      <template v-else-if="info">
        <dl class="kv">
          <dt>数据目录</dt>
          <dd class="mono">{{ info.data_dir }}</dd>
          <dt>书稿目录</dt>
          <dd class="mono">{{ info.books_dir }} <span v-if="!info.writable" class="tag tag-accent">不可写</span></dd>
          <dt>磁盘</dt>
          <dd>
            已用 {{ fmtBytes(info.disk.used) }} / 总共 {{ fmtBytes(info.disk.total) }} · 可用 {{ fmtBytes(info.disk.free) }}
            <div class="disk-bar"><span :style="{ width: Math.min(100, (info.disk.used / info.disk.total) * 100) + '%' }"></span></div>
          </dd>
        </dl>

        <label class="field-label" for="storage-books">修改书稿目录 <span class="opt">绝对路径；已建作品不会自动搬迁</span></label>
        <div class="row">
          <input id="storage-books" v-model="booksDir" class="input mono" spellcheck="false" />
          <button class="btn btn-primary" :disabled="saving || booksDir.trim() === info.books_dir" @click="save">
            {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>
        <p class="field-hint">默认是 <span class="mono">{{ info.default_books_dir }}</span>，也是首次初始化时的默认值。</p>

        <div v-if="error" class="error-text">{{ error }}</div>
        <div v-if="saved" class="ok-text">已保存，新作品会写到新的书稿目录。</div>
      </template>

      <div class="modal-foot">
        <span class="hint">备份：直接把整个书稿目录打包，或在设置页导出作品包（后续版本）。</span>
        <button class="btn btn-ghost" @click="emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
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
  color: var(--ink-2);
}
.loading {
  padding: 24px 0;
  color: var(--ink-3);
}
.kv {
  display: grid;
  grid-template-columns: 84px 1fr;
  gap: 8px 14px;
  margin: 18px 0 4px;
  padding: 14px 16px;
  background: var(--surface-2);
  border-radius: 10px;
  font-size: 13px;
}
.kv dt {
  color: var(--ink-3);
}
.kv dd {
  margin: 0;
  word-break: break-all;
}
.mono {
  font-family: var(--font-mono);
  font-size: 12.5px;
}
.disk-bar {
  margin-top: 6px;
  height: 6px;
  border-radius: 3px;
  background: var(--line);
  overflow: hidden;
}
.disk-bar span {
  display: block;
  height: 100%;
  background: var(--jade);
}
.row {
  display: flex;
  gap: 10px;
}
.ok-text {
  margin-top: 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--jade-soft);
  color: var(--jade);
  font-size: 12.5px;
}
</style>
