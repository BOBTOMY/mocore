<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, type ModelInfo, type Provider, type ProviderTemplate } from '../api'

const props = defineProps<{ provider: Provider | null; templates: ProviderTemplate[] }>()
const emit = defineEmits<{ close: []; saved: [provider: Provider] }>()

const isEdit = computed(() => !!props.provider)

const templateKey = ref('')
const name = ref(props.provider?.name ?? '')
const protocol = ref(props.provider?.protocol ?? 'openai')
const baseUrl = ref(props.provider?.base_url ?? '')
const thinkingMode = ref<string | null>(props.provider?.thinking_mode ?? null)
const apiKey = ref('')
const clearKey = ref(false)
const modelsText = ref(modelsToText(props.provider?.models ?? []))
const error = ref('')
const saving = ref(false)

const PROTOCOLS = [
  { id: 'openai', label: 'OpenAI 兼容' },
  { id: 'anthropic', label: 'Anthropic' },
  { id: 'ollama', label: '本地 Ollama' },
]

function modelsToText(models: ModelInfo[]): string {
  return models.map((m) => (m.label && m.label !== m.id ? `${m.id} | ${m.label}` : m.id)).join('\n')
}

function parseModels(text: string, original: ModelInfo[]): ModelInfo[] {
  const byId = new Map(original.map((m) => [m.id, m]))
  const out: ModelInfo[] = []
  const seen = new Set<string>()
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line) continue
    const parts = line.split('|').map((s) => s.trim())
    const id = parts[0]
    if (!id || seen.has(id)) continue
    seen.add(id)
    const base: ModelInfo =
      byId.get(id) ?? { id, label: id, context_window: 0, max_output: 0, supports_structured: false, reasoning: null }
    out.push({ ...base, id, label: parts[1] || base.label || id })
  }
  return out
}

function applyTemplate(key: string) {
  templateKey.value = key
  const tpl = props.templates.find((t) => t.key === key)
  if (!tpl) return
  name.value = tpl.name
  protocol.value = tpl.protocol
  baseUrl.value = tpl.base_url
  thinkingMode.value = tpl.thinking_mode ?? null
  modelsText.value = modelsToText(tpl.models)
  apiKey.value = ''
}

async function submit() {
  error.value = ''
  if (!name.value.trim()) {
    error.value = '请填写服务商名称'
    return
  }
  if (!/^https?:\/\//.test(baseUrl.value.trim())) {
    error.value = 'Base URL 需以 http:// 或 https:// 开头'
    return
  }
  saving.value = true
  try {
    const models = parseModels(modelsText.value, props.provider?.models ?? [])
    if (isEdit.value && props.provider) {
      const payload: Record<string, unknown> = {
        name: name.value.trim(),
        protocol: protocol.value,
        base_url: baseUrl.value.trim(),
        models,
        thinking_mode: thinkingMode.value,
      }
      if (apiKey.value.trim()) payload.api_key = apiKey.value.trim()
      else if (clearKey.value) payload.api_key = ''
      const saved = await api<Provider>(`/models/providers/${props.provider.id}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      })
      emit('saved', saved)
    } else {
      const payload: Record<string, unknown> = {
        name: name.value.trim(),
        protocol: protocol.value,
        base_url: baseUrl.value.trim(),
        models,
        thinking_mode: thinkingMode.value,
      }
      if (apiKey.value.trim()) payload.api_key = apiKey.value.trim()
      const saved = await api<Provider>('/models/providers', { method: 'POST', body: JSON.stringify(payload) })
      emit('saved', saved)
    }
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal" role="dialog" aria-modal="true" :aria-label="isEdit ? '编辑服务商' : '添加服务商'">
      <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>
      <span class="eyebrow">模型服务</span>
      <h2 class="modal-title">{{ isEdit ? `编辑「${provider?.name}」` : '添加服务商' }}</h2>
      <p class="modal-sub">API Key 只在服务端加密保存（AES-256-GCM），界面与日志里只出现掩码。</p>

      <template v-if="!isEdit">
        <label class="field-label" for="pv-tpl">从模板开始 <span class="opt">自动填好名称、协议、Base URL 与常用模型</span></label>
        <select id="pv-tpl" class="input" :value="templateKey" @change="applyTemplate(($event.target as HTMLSelectElement).value)">
          <option value="">自定义（手动填写）</option>
          <option v-for="t in templates" :key="t.key" :value="t.key">{{ t.name }}</option>
        </select>
      </template>

      <label class="field-label" for="pv-name">名称</label>
      <input id="pv-name" v-model="name" class="input" maxlength="40" placeholder="例如：DeepSeek / 本地 Ollama" />

      <label class="field-label">协议</label>
      <div class="seg">
        <button v-for="p in PROTOCOLS" :key="p.id" type="button" class="seg-btn" :class="{ on: protocol === p.id }" @click="protocol = p.id">
          {{ p.label }}
        </button>
      </div>

      <label class="field-label" for="pv-base">Base URL</label>
      <input id="pv-base" v-model="baseUrl" class="input mono" spellcheck="false" placeholder="https://api.deepseek.com" />
      <p class="field-hint">
        DeepSeek 官方 OpenAI 兼容地址就是 <span class="mono">https://api.deepseek.com</span>（无需 <span class="mono">/v1</span>）；其他兼容网关通常以 <span class="mono">/v1</span> 结尾；Ollama 填到端口即可，例如 <span class="mono">http://192.168.1.10:11434</span>。以厂商最新文档为准。
      </p>

      <label class="field-label" for="pv-key">
        API Key
        <span class="opt">{{ isEdit ? (provider?.has_key ? `已保存 ${provider?.key_masked}` : '尚未填写') : '可先留空，之后再填' }}</span>
      </label>
      <input
        id="pv-key"
        v-model="apiKey"
        type="password"
        class="input mono"
        autocomplete="off"
        :placeholder="isEdit ? (provider?.has_key ? '留空表示不修改' : 'sk-…') : 'sk-…'"
      />
      <label v-if="isEdit && provider?.has_key" class="clear-key">
        <input v-model="clearKey" type="checkbox" :disabled="!!apiKey.trim()" />
        清除已保存的 Key
      </label>
      <p v-if="protocol === 'ollama'" class="field-hint">本地 Ollama 不需要 Key，留空即可。</p>

      <label class="field-label" for="pv-models">
        模型列表
        <span class="opt">每行一个：<span class="mono">模型ID</span> 或 <span class="mono">模型ID | 显示名</span></span>
      </label>
      <textarea
        id="pv-models"
        v-model="modelsText"
        class="textarea mono"
        rows="4"
        spellcheck="false"
        placeholder="deepseek-flash | DeepSeek V4.1 Flash&#10;deepseek-v4-pro | DeepSeek V4 Pro"
      ></textarea>
      <p class="field-hint">保存后可在卡片上用「发现模型 / 测试连接」自动补齐或核对；Ollama 请保存后点「发现模型」。</p>

      <div v-if="error" class="error-text">{{ error }}</div>

      <div class="modal-foot">
        <span class="hint"></span>
        <button class="btn btn-ghost" type="button" @click="emit('close')">取消</button>
        <button class="btn btn-primary" type="button" :disabled="saving" @click="submit">{{ saving ? '保存中…' : '保存' }}</button>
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
  font-size: 22px;
  font-weight: 700;
}
.modal-sub {
  margin: 4px 0 2px;
  font-size: 12.5px;
  color: var(--ink-2);
}
.mono {
  font-family: var(--font-mono);
  font-size: 12.5px;
}
.seg {
  display: flex;
  gap: 6px;
}
.seg-btn {
  flex: 1;
  height: 34px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--surface-2);
  color: var(--ink-2);
  font-size: 12.5px;
  cursor: pointer;
}
.seg-btn.on {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.clear-key {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--ink-2);
  cursor: pointer;
}
</style>
