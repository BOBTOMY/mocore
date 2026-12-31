<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ content: string }>()

interface Block {
  type: 'h1' | 'h2' | 'h3' | 'p' | 'li' | 'quote'
  html: string
}

function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function inline(s: string): string {
  return esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
}

const blocks = computed<Block[]>(() => {
  const out: Block[] = []
  let para: string[] = []
  const flush = () => {
    if (para.length) {
      out.push({ type: 'p', html: inline(para.join(' ')) })
      para = []
    }
  }
  for (const raw of (props.content || '').split('\n')) {
    const t = raw.trim()
    if (!t) {
      flush()
      continue
    }
    let m: RegExpExecArray | null
    if ((m = /^#\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h1', html: inline(m[1]) })
    } else if ((m = /^##\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h2', html: inline(m[1]) })
    } else if ((m = /^###\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'h3', html: inline(m[1]) })
    } else if ((m = /^[-*]\s+(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'li', html: inline(m[1]) })
    } else if ((m = /^>\s?(.*)$/.exec(t))) {
      flush()
      out.push({ type: 'quote', html: inline(m[1]) })
    } else if (/^\d+\.\s+/.test(t)) {
      flush()
      out.push({ type: 'li', html: inline(t) })
    } else {
      para.push(t)
    }
  }
  flush()
  return out
})
</script>

<template>
  <div class="md-view">
    <template v-for="(b, i) in blocks" :key="i">
      <h2 v-if="b.type === 'h1'" class="md-h1" v-html="b.html"></h2>
      <h3 v-else-if="b.type === 'h2'" class="md-h2" v-html="b.html"></h3>
      <h4 v-else-if="b.type === 'h3'" class="md-h3" v-html="b.html"></h4>
      <div v-else-if="b.type === 'li'" class="md-li"><span class="md-dot">•</span><span v-html="b.html"></span></div>
      <blockquote v-else-if="b.type === 'quote'" class="md-quote" v-html="b.html"></blockquote>
      <p v-else class="md-p" v-html="b.html"></p>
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
</style>
