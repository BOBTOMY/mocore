<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { splitForSpeech } from '../text'

/**
 * 语音朗读（TTS）：直接调用浏览器内置 Web Speech API（window.speechSynthesis）。
 * 不消耗模型 token、不上传正文；按句切块依次朗读，规避 Chrome 长句中途截断的问题。
 * 音色取决于当前设备 / 浏览器提供的系统语音包（Chrome、Edge、Safari 自带中文音色）。
 */
const props = defineProps<{ text: string; title?: string }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const supported = typeof window !== 'undefined' && 'speechSynthesis' in window && typeof SpeechSynthesisUtterance !== 'undefined'
const RATES = [0.8, 1, 1.2, 1.5, 1.8]

const chunks = computed(() => splitForSpeech(props.text || ''))
const idx = ref(0)
const playing = ref(false)
const paused = ref(false)
const done = ref(false)
const errMsg = ref('')
const voices = ref<SpeechSynthesisVoice[]>([])
const voiceURI = ref(localStorage.getItem('mocore.tts.voice') || '')
const rate = ref(Number(localStorage.getItem('mocore.tts.rate') || '1') || 1)
if (!RATES.includes(rate.value)) rate.value = 1

let runId = 0

const zhVoices = computed(() => {
  const all = voices.value
  const zh = all.filter((v) => /^zh/i.test(v.lang) || /中文|普通话|Chinese|Mandarin|國語|国语/i.test(v.name))
  const pool = zh.length ? zh : all
  return [...pool].sort((a, b) => Number(b.localService) - Number(a.localService))
})
const current = computed(() => chunks.value[idx.value] || '')
const progressText = computed(() => {
  if (!chunks.value.length) return '0 / 0'
  if (done.value) return `${chunks.value.length} / ${chunks.value.length}`
  return `${Math.min(idx.value + 1, chunks.value.length)} / ${chunks.value.length}`
})

function loadVoices() {
  if (!supported) return
  voices.value = window.speechSynthesis.getVoices()
  if (!zhVoices.value.length) return
  const saved = zhVoices.value.find((v) => v.voiceURI === voiceURI.value)
  if (!saved) {
    const pick = zhVoices.value.find((v) => /^zh[-_]CN/i.test(v.lang)) || zhVoices.value[0]
    voiceURI.value = pick.voiceURI
    try {
      localStorage.setItem('mocore.tts.voice', pick.voiceURI)
    } catch {
      /* ignore */
    }
  }
}

function finish() {
  playing.value = false
  paused.value = false
  done.value = true
  idx.value = chunks.value.length
}

/** 从第 start 段开始（重新）朗读。在点击事件里同步调用，满足移动端 Safari 的手势要求。 */
function speakFrom(start: number) {
  if (!supported) return
  if (!chunks.value.length) {
    errMsg.value = '当前正文没有可朗读的文字'
    return
  }
  window.speechSynthesis.cancel()
  const myRun = ++runId
  let i = Math.max(0, Math.min(start, chunks.value.length - 1))
  errMsg.value = ''
  paused.value = false
  done.value = false
  playing.value = true

  const next = () => {
    if (myRun !== runId) return
    if (i >= chunks.value.length) {
      finish()
      return
    }
    idx.value = i
    const u = new SpeechSynthesisUtterance(chunks.value[i])
    const v = zhVoices.value.find((x) => x.voiceURI === voiceURI.value) || zhVoices.value[0]
    u.lang = v?.lang || 'zh-CN'
    if (v) u.voice = v
    u.rate = rate.value
    u.pitch = 1
    u.onend = () => {
      if (myRun !== runId) return
      i += 1
      next()
    }
    u.onerror = (ev) => {
      if (myRun !== runId) return
      const err = (ev as SpeechSynthesisErrorEvent).error
      if (err === 'interrupted' || err === 'canceled') return
      if (err === 'not-allowed') {
        playing.value = false
        paused.value = false
        errMsg.value = '浏览器拦截了朗读，请再点一次播放按钮'
        return
      }
      // 其它单段错误（如某段音色不支持）：跳过这一段继续，避免整篇卡死
      i += 1
      next()
    }
    window.speechSynthesis.speak(u)
  }
  next()
}

/** 供父组件在「朗读」按钮点击后（nextTick）调用，保证首次播放落在用户手势内。 */
function start() {
  if (!supported) return
  loadVoices()
  speakFrom(0)
}

function toggle() {
  if (!supported) return
  if (done.value) {
    speakFrom(0)
    return
  }
  if (playing.value) {
    window.speechSynthesis.pause()
    playing.value = false
    paused.value = true
    return
  }
  if (paused.value) {
    window.speechSynthesis.resume()
    paused.value = false
    playing.value = true
    return
  }
  speakFrom(idx.value)
}

function stop() {
  runId += 1
  if (supported) window.speechSynthesis.cancel()
  playing.value = false
  paused.value = false
  done.value = false
  idx.value = 0
}

/** 打开局部打磨面板时自动暂停（保留进度，可在朗读条上继续） */
function pause() {
  if (!supported) return
  if (playing.value) {
    window.speechSynthesis.pause()
    playing.value = false
    paused.value = true
  }
}

function onRate() {
  try {
    localStorage.setItem('mocore.tts.rate', String(rate.value))
  } catch {
    /* ignore */
  }
  if (playing.value || paused.value) speakFrom(idx.value)
}

function onVoice() {
  try {
    localStorage.setItem('mocore.tts.voice', voiceURI.value)
  } catch {
    /* ignore */
  }
  if (playing.value || paused.value) speakFrom(idx.value)
}

function close() {
  stop()
  emit('close')
}

onMounted(() => {
  if (!supported) return
  loadVoices()
  window.speechSynthesis.addEventListener('voiceschanged', loadVoices)
})

onBeforeUnmount(() => {
  runId += 1
  if (supported) {
    window.speechSynthesis.removeEventListener('voiceschanged', loadVoices)
    window.speechSynthesis.cancel()
  }
})

defineExpose({ start, stop, pause })
</script>

<template>
  <div v-if="supported" class="tts-bar" role="region" aria-label="语音朗读">
    <div class="tts-main">
      <span class="tts-tag">朗读</span>
      <div class="tts-now">
        <div class="tts-title">
          {{ title || '当前正文' }} · <span class="tts-progress">{{ progressText }}</span>
          <span v-if="paused" class="tts-state">已暂停</span>
          <span v-else-if="done" class="tts-state ok">已读完</span>
        </div>
        <div class="tts-chunk" :class="{ warn: !!errMsg }">
          {{ errMsg || (done ? '全文朗读完毕，点「重听」可从头再播' : current) }}
        </div>
      </div>
      <div class="tts-ctrl">
        <button class="tts-btn" title="上一段" :disabled="idx <= 0 || done" @click="speakFrom(idx - 1)">⏮</button>
        <button class="tts-btn primary" :title="playing ? '暂停' : done ? '重听' : '播放'" @click="toggle">
          {{ playing ? '⏸' : done ? '↻' : '▶' }}
        </button>
        <button class="tts-btn" title="下一段" :disabled="done || idx >= chunks.length - 1" @click="speakFrom(idx + 1)">⏭</button>
        <button class="tts-btn" title="停止" :disabled="!playing && !paused" @click="stop">⏹</button>
      </div>
    </div>
    <div class="tts-opts">
      <label>
        语速
        <select v-model.number="rate" aria-label="朗读语速" @change="onRate">
          <option v-for="r in RATES" :key="r" :value="r">{{ r }}×</option>
        </select>
      </label>
      <label class="tts-voice">
        音色
        <select v-model="voiceURI" aria-label="朗读音色" :disabled="!zhVoices.length" @change="onVoice">
          <option v-if="!zhVoices.length" value="">系统未提供可用音色</option>
          <option v-for="v in zhVoices" :key="v.voiceURI" :value="v.voiceURI">{{ v.name }}（{{ v.lang }}）</option>
        </select>
      </label>
      <button class="tts-close" title="关闭朗读" aria-label="关闭朗读" @click="close">✕</button>
    </div>
  </div>
  <div v-else class="tts-bar tts-unsupported" role="alert">
    <div class="tts-now">
      <div class="tts-title">当前浏览器不支持语音朗读</div>
      <div class="tts-chunk">朗读依赖浏览器内置的 Web Speech API；请换用 Chrome / Edge / Safari，或使用系统自带的「朗读屏幕」功能。</div>
    </div>
    <button class="tts-close" title="关闭" aria-label="关闭" @click="emit('close')">✕</button>
  </div>
</template>

<style scoped>
.tts-bar {
  position: fixed;
  left: 50%;
  bottom: 18px;
  transform: translateX(-50%);
  z-index: 60;
  width: min(760px, calc(100vw - 28px));
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 12px;
  box-shadow: 0 8px 30px rgba(31, 29, 26, 0.18);
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.tts-main {
  display: flex;
  align-items: center;
  gap: 10px;
}
.tts-tag {
  flex: none;
  font-family: var(--font-serif);
  font-size: 12px;
  font-weight: 700;
  color: var(--accent);
  border: 1px solid var(--accent);
  border-radius: 5px;
  padding: 2px 5px;
  letter-spacing: 0.08em;
}
.tts-now {
  flex: 1;
  min-width: 0;
}
.tts-title {
  font-size: 12px;
  color: var(--ink-2);
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.tts-progress {
  font-variant-numeric: tabular-nums;
  color: var(--ink-3);
}
.tts-state {
  font-size: 11px;
  color: var(--gold);
  background: var(--gold-soft);
  border-radius: 4px;
  padding: 0 5px;
}
.tts-state.ok {
  color: var(--jade);
  background: var(--jade-soft);
}
.tts-chunk {
  font-family: var(--font-serif);
  font-size: 13px;
  line-height: 1.55;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tts-chunk.warn {
  color: var(--danger);
  font-family: var(--font-sans);
}
.tts-ctrl {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
}
.tts-btn {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  cursor: pointer;
  display: grid;
  place-items: center;
  font-size: 13px;
  line-height: 1;
  color: var(--ink-2);
}
.tts-btn:hover:not(:disabled) {
  border-color: var(--line-strong);
  color: var(--ink);
}
.tts-btn:disabled {
  opacity: 0.4;
  cursor: default;
}
.tts-btn.primary {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
  font-size: 15px;
}
.tts-opts {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 12px;
  color: var(--ink-2);
  border-top: 1px dashed var(--line);
  padding-top: 6px;
}
.tts-opts label {
  display: flex;
  align-items: center;
  gap: 5px;
}
.tts-opts select {
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #fff;
  padding: 2px 6px;
  font-size: 12px;
  max-width: 190px;
}
.tts-voice {
  flex: 1;
  min-width: 0;
}
.tts-voice select {
  flex: 1;
  min-width: 0;
}
.tts-close {
  margin-left: auto;
  border: none;
  background: transparent;
  cursor: pointer;
  color: var(--ink-3);
  font-size: 14px;
  padding: 2px 6px;
  border-radius: 6px;
}
.tts-close:hover {
  background: var(--surface-2);
  color: var(--ink);
}
.tts-unsupported {
  flex-direction: row;
  align-items: center;
  gap: 12px;
}
@media (max-width: 720px) {
  .tts-bar {
    bottom: 10px;
    padding: 8px 10px;
  }
  .tts-opts {
    flex-wrap: wrap;
    gap: 8px;
  }
  .tts-btn {
    width: 34px;
    height: 34px;
  }
}
</style>
