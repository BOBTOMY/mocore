<script setup lang="ts">
import { ref } from 'vue'
import { api, type GenreLine, type Project } from '../api'

const props = defineProps<{ genreLines: GenreLine[] }>()
const emit = defineEmits<{ close: []; created: [project: Project] }>()

const name = ref('')
const idea = ref('')
const selected = ref(props.genreLines[0]?.id ?? 'shuang-gan')
const error = ref('')
const submitting = ref(false)

async function submit() {
  error.value = ''
  if (!selected.value) {
    error.value = '请选择一条线路'
    return
  }
  submitting.value = true
  try {
    const project = await api<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify({ name: name.value, idea: idea.value, genre_line: selected.value }),
    })
    emit('created', project)
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    submitting.value = false
  }
}

const lineTag: Record<string, string> = {
  'shuang-gan': 'tag-accent',
  'zhi-gan': 'tag-jade',
  'qing-gan': 'tag-gold',
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal" role="dialog" aria-modal="true" aria-label="新建作品">
      <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>

      <span class="eyebrow">新建作品</span>
      <h2 class="modal-title">一句话，开一本书</h2>
      <p class="modal-sub">不用写全，写下最想写的那个画面，或最想写的那个人。</p>

      <form @submit.prevent="submit">
        <label class="field-label" for="nb-name">书名 <span class="opt">可留空，构思环节再定</span></label>
        <input id="nb-name" v-model="name" class="input" maxlength="60" placeholder="例如：我在副本里当幕后BOSS" />

        <label class="field-label" for="nb-idea">一句话脑洞</label>
        <textarea
          id="nb-idea"
          v-model="idea"
          class="textarea"
          rows="2"
          maxlength="2000"
          placeholder="例如：被逐出师门的杂役，要在宗门大比上给师兄洗冤。"
        ></textarea>

        <label class="field-label">
          选一条线路 <span class="opt">三条长篇线路独立，不混搭；进入写作后换线需二次确认</span>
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

        <div v-if="error" class="error-text">{{ error }}</div>

        <div class="modal-foot">
          <span class="hint">创建后停在「构思」环节 —— 之后你会先看到题材判断与线路建议，再决定要不要往下走。</span>
          <button type="button" class="btn btn-ghost" @click="emit('close')">取消</button>
          <button type="submit" class="btn btn-primary" :disabled="submitting">
            {{ submitting ? '创建中…' : '开始构思 →' }}
          </button>
        </div>
      </form>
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
  .line-grid {
    grid-template-columns: 1fr;
  }
}
</style>
