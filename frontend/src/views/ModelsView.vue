<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import {
  api,
  type Provider,
  type ProviderTemplate,
  type RouteRef,
  type RoutesConfig,
  type TaskDef,
  type TestResult,
} from '../api'
import ProviderModal from '../components/ProviderModal.vue'

const loading = ref(true)
const loadError = ref('')
const providers = ref<Provider[]>([])
const templates = ref<ProviderTemplate[]>([])
const routes = ref<RoutesConfig | null>(null)

const testResults = reactive<Record<string, TestResult>>({})
const testing = ref<string | null>(null)
const discovering = ref<string | null>(null)

const showModal = ref(false)
const editing = ref<Provider | null>(null)
const deleting = ref<Provider | null>(null)
const deleteBusy = ref(false)

const savingRoutes = ref(false)
const routesSaved = ref('')
const toast = ref('')
const toastBad = ref(false)

// 旧版思考强度（仅非 DeepSeek 的既有配置兼容显示）
const REASONING_OPTIONS = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
]
// DeepSeek 官方思考模式：thinking.type = enabled/disabled + reasoning_effort = high/max
const THINKING_OPTIONS = [
  { value: '', label: '默认（思考·高）' },
  { value: 'off', label: '非思考' },
  { value: 'high', label: '思考·高' },
  { value: 'max', label: '思考·最高' },
]

const providersWithModels = computed(() => providers.value.filter((p) => p.models.length > 0))
const tasks = computed<TaskDef[]>(() => routes.value?.tasks ?? [])
const unifiedKey = computed(() => {
  const u = routes.value?.unified
  return u ? `${u.provider}::${u.model}` : ''
})

function flash(msg: string, bad = false) {
  toast.value = msg
  toastBad.value = bad
  window.setTimeout(() => {
    if (toast.value === msg) toast.value = ''
  }, 2800)
}

async function loadAll() {
  loading.value = true
  loadError.value = ''
  try {
    const [p, t, r] = await Promise.all([
      api<{ items: Provider[] }>('/models/providers'),
      api<{ items: ProviderTemplate[] }>('/models/templates'),
      api<RoutesConfig>('/models/routes'),
    ])
    providers.value = p.items
    templates.value = t.items
    routes.value = r
  } catch (e) {
    loadError.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

async function refreshProviders() {
  const p = await api<{ items: Provider[] }>('/models/providers')
  providers.value = p.items
}

async function testProvider(p: Provider) {
  testing.value = p.id
  try {
    testResults[p.id] = await api<TestResult>(`/models/providers/${p.id}/test`, { method: 'POST' })
  } catch (e) {
    testResults[p.id] = { ok: false, latency_ms: 0, message: (e as Error).message, models: [] }
  } finally {
    testing.value = null
  }
}

async function discover(p: Provider) {
  discovering.value = p.id
  try {
    const updated = await api<Provider>(`/models/providers/${p.id}/discover`, { method: 'POST' })
    const idx = providers.value.findIndex((x) => x.id === p.id)
    if (idx >= 0) providers.value[idx] = updated
    flash(`已发现 ${updated.discovered?.length ?? 0} 个模型`)
  } catch (e) {
    flash(`发现模型失败：${(e as Error).message}`, true)
  } finally {
    discovering.value = null
  }
}

function openCreate() {
  editing.value = null
  showModal.value = true
}

function openEdit(p: Provider) {
  editing.value = p
  showModal.value = true
}

async function onSaved(saved: Provider) {
  showModal.value = false
  try {
    await refreshProviders()
    routes.value = await api<RoutesConfig>('/models/routes')
    flash(`已保存「${saved.name}」`)
  } catch (e) {
    flash((e as Error).message, true)
  }
}

async function confirmDelete() {
  const p = deleting.value
  if (!p) return
  deleteBusy.value = true
  try {
    await api(`/models/providers/${p.id}`, { method: 'DELETE' })
    deleting.value = null
    delete testResults[p.id]
    await refreshProviders()
    routes.value = await api<RoutesConfig>('/models/routes')
    flash(`已删除「${p.name}」`)
  } catch (e) {
    deleting.value = null
    flash((e as Error).message, true)
  } finally {
    deleteBusy.value = false
  }
}

/* ------------------------------- 路由表 ------------------------------- */

function parseKey(key: string): RouteRef | null {
  const idx = key.indexOf('::')
  if (idx < 0) return null
  return { provider: key.slice(0, idx), model: key.slice(idx + 2) }
}

function refOf(taskId: string): RouteRef | null {
  const cfg = routes.value
  if (!cfg) return null
  if (cfg.mode === 'unified') return cfg.unified
  return cfg.routes[taskId] ?? cfg.unified
}

function keyOf(taskId: string): string {
  const ref = refOf(taskId)
  return ref ? `${ref.provider}::${ref.model}` : ''
}

function isKnownKey(taskId: string): boolean {
  const key = keyOf(taskId)
  return providersWithModels.value.some((p) => p.models.some((m) => `${p.id}::${m.id}` === key))
}

type ThinkingKind = 'deepseek' | 'legacy' | null

/** 该路由是否显示思考选项：DeepSeek 服务商显示 默认/非思考/思考·高/思考·最高；旧配置按旧口径显示 */
function thinkingKindFor(ref: RouteRef | null): ThinkingKind {
  if (!ref) return null
  const prov = providers.value.find((p) => p.id === ref.provider)
  if (prov?.thinking_mode === 'deepseek') return 'deepseek'
  const meta = prov?.models.find((m) => m.id === ref.model)
  if (ref.reasoning || meta?.reasoning) return 'legacy'
  return null
}

async function saveRoutes(payload: Record<string, unknown>) {
  savingRoutes.value = true
  try {
    routes.value = await api<RoutesConfig>('/models/routes', { method: 'PUT', body: JSON.stringify(payload) })
    routesSaved.value = '已保存'
    window.setTimeout(() => {
      if (routesSaved.value === '已保存') routesSaved.value = ''
    }, 1800)
  } catch (e) {
    flash(`路由保存失败：${(e as Error).message}`, true)
    try {
      routes.value = await api<RoutesConfig>('/models/routes')
    } catch {
      /* ignore */
    }
  } finally {
    savingRoutes.value = false
  }
}

function changeRoute(taskId: string, key: string) {
  const ref = parseKey(key)
  const cfg = routes.value
  if (!ref || !cfg) return
  const prev = refOf(taskId)
  const next: RouteRef = { provider: ref.provider, model: ref.model }
  // 同一服务商内换模型时保留已选的思考模式；换服务商则回到新服务商默认
  if (prev && prev.provider === ref.provider) {
    if (prev.thinking) next.thinking = prev.thinking
    if (prev.reasoning) next.reasoning = prev.reasoning
  }
  const nextRoutes = { ...cfg.routes, [taskId]: next }
  saveRoutes({ mode: 'fine', routes: nextRoutes, unified: cfg.unified })
}

function changeThinking(taskId: string, value: string) {
  const cfg = routes.value
  const ref = refOf(taskId)
  if (!cfg || !ref) return
  const next: RouteRef = { provider: ref.provider, model: ref.model }
  if (value) next.thinking = value
  const nextRoutes = { ...cfg.routes, [taskId]: next }
  saveRoutes({ mode: 'fine', routes: nextRoutes, unified: cfg.unified })
}

function changeReasoning(taskId: string, value: string) {
  const cfg = routes.value
  const ref = refOf(taskId)
  if (!cfg || !ref) return
  const next: RouteRef = { provider: ref.provider, model: ref.model }
  if (value) next.reasoning = value
  const nextRoutes = { ...cfg.routes, [taskId]: next }
  saveRoutes({ mode: 'fine', routes: nextRoutes, unified: cfg.unified })
}

function changeUnified(key: string) {
  const ref = parseKey(key)
  const cfg = routes.value
  if (!ref || !cfg) return
  const prev = cfg.unified
  const next: RouteRef = { provider: ref.provider, model: ref.model }
  if (prev && prev.provider === ref.provider) {
    if (prev.thinking) next.thinking = prev.thinking
    if (prev.reasoning) next.reasoning = prev.reasoning
  }
  saveRoutes({ mode: cfg.mode, routes: cfg.routes, unified: next })
}

function changeUnifiedThinking(value: string) {
  const cfg = routes.value
  if (!cfg) return
  const next: RouteRef = { provider: cfg.unified.provider, model: cfg.unified.model }
  if (value) next.thinking = value
  saveRoutes({ mode: cfg.mode, routes: cfg.routes, unified: next })
}

function changeUnifiedReasoning(value: string) {
  const cfg = routes.value
  if (!cfg) return
  const next: RouteRef = { provider: cfg.unified.provider, model: cfg.unified.model }
  if (value) next.reasoning = value
  saveRoutes({ mode: cfg.mode, routes: cfg.routes, unified: next })
}

function switchMode(mode: 'fine' | 'unified') {
  const cfg = routes.value
  if (!cfg || cfg.mode === mode) return
  if (mode === 'unified') {
    const first = cfg.unified ?? Object.values(cfg.routes)[0]
    saveRoutes({ mode: 'unified', unified: first })
  } else {
    saveRoutes({ mode: 'fine', routes: cfg.routes, unified: cfg.unified })
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="models-page">
    <header class="topbar">
      <router-link to="/" class="brand">
        <span class="seal">墨</span>
        <span class="brand-name">墨核<em>MoCore</em></span>
      </router-link>
      <span class="tb-sep">/</span>
      <span class="tb-title">设置 · 模型服务</span>
      <div class="spacer"></div>
      <router-link to="/settings/rules" class="btn btn-text btn-sm">规则包</router-link>
      <router-link to="/" class="btn btn-text btn-sm">← 返回书架</router-link>
    </header>

    <main class="wrap">
      <div class="page-head">
        <h1>模型服务</h1>
        <p>填好自己的 API Key，模型随你选：云端、自建网关、局域网 Ollama 都行。首次初始化已预置 DeepSeek 模板，填入 Key 即可开写。</p>
      </div>

      <div v-if="loadError" class="error-text">{{ loadError }}</div>
      <div v-else-if="loading" class="loading">读取中…</div>

      <template v-else>
        <!-- 服务商 -->
        <section class="section">
          <div class="sec-head">
            <h2 class="sec-title">服务商</h2>
            <span class="sec-sub">Key 加密保存，界面只显示掩码</span>
            <div class="spacer"></div>
            <button class="btn btn-primary btn-sm" @click="openCreate">＋ 添加服务商</button>
          </div>

          <div v-if="!providers.length" class="empty-card">还没有服务商，点右上角「添加服务商」开始。</div>

          <article v-for="p in providers" :key="p.id" class="pv-card">
            <div class="pv-top">
              <span
                class="pv-dot"
                :class="{ ok: testResults[p.id]?.ok, bad: testResults[p.id] && !testResults[p.id].ok, filled: p.has_key || p.protocol === 'ollama' }"
              ></span>
              <b class="pv-name">{{ p.name }}</b>
              <span class="tag tag-gray">{{ p.protocol_label }}</span>
              <span v-if="p.thinking_mode === 'deepseek'" class="tag tag-gray">支持思考 / 非思考</span>
              <span v-if="p.default" class="tag tag-jade">默认</span>
              <span v-if="testResults[p.id]" class="pv-test" :class="{ bad: !testResults[p.id].ok }">
                {{ testResults[p.id].ok ? `已连接 · ${testResults[p.id].latency_ms}ms` : '连接失败' }}
              </span>
              <div class="spacer"></div>
              <div class="pv-actions">
                <button class="btn btn-ghost btn-sm" :disabled="testing === p.id" @click="testProvider(p)">
                  {{ testing === p.id ? '测试中…' : '测试连接' }}
                </button>
                <button v-if="p.protocol === 'ollama' || p.protocol === 'openai'" class="btn btn-ghost btn-sm" :disabled="discovering === p.id" @click="discover(p)">
                  {{ discovering === p.id ? '发现中…' : '发现模型' }}
                </button>
                <button class="btn btn-text btn-sm" @click="openEdit(p)">编辑</button>
                <button class="btn btn-text btn-sm danger" @click="deleting = p">删除</button>
              </div>
            </div>

            <div class="pv-meta">
              <span class="mono">{{ p.base_url }}</span>
              <span class="sep">·</span>
              <span v-if="p.protocol === 'ollama'" class="pv-key">本地无需 Key</span>
              <span v-else-if="p.has_key" class="pv-key">Key <span class="mono">{{ p.key_masked }}</span></span>
              <span v-else class="pv-key warn">未填 Key</span>
              <span class="sep">·</span>
              <span>{{ p.models.length }} 个模型</span>
            </div>

            <div v-if="p.models.length" class="pv-models">
              <span v-for="m in p.models" :key="m.id" class="model-chip" :title="m.context_window ? `上下文 ${m.context_window} · 最大输出 ${m.max_output || '—'}` : ''">
                {{ m.id }}
              </span>
            </div>

            <div v-if="testResults[p.id] && !testResults[p.id].ok" class="pv-error">{{ testResults[p.id].message }}</div>
          </article>
        </section>

        <!-- 路由表 -->
        <section v-if="routes" class="section">
          <div class="sec-head">
            <h2 class="sec-title">模型路由</h2>
            <span class="sec-sub">哪个任务用哪个模型，改完即保存</span>
            <div class="spacer"></div>
            <span v-if="savingRoutes" class="saved-tip">保存中…</span>
            <span v-else-if="routesSaved" class="saved-tip ok">{{ routesSaved }} ✓</span>
            <div class="mode-toggle">
              <button :class="{ on: routes.mode === 'unified' }" @click="switchMode('unified')">统一模型</button>
              <button :class="{ on: routes.mode === 'fine' }" @click="switchMode('fine')">按任务精细分配</button>
            </div>
          </div>

          <div v-if="!providersWithModels.length" class="empty-card">先给服务商配上模型（编辑服务商填写模型列表，或点「发现模型」），再来分配路由。</div>

          <!-- 统一模型 -->
          <div v-else-if="routes.mode === 'unified'" class="route-unified">
            <div class="route-row">
              <div class="rt-task">
                <b>全部任务</b>
                <span class="rt-desc">构思、深化、规划、初稿、审查、定稿、摘要都用同一个模型</span>
              </div>
              <select class="input sel" :value="unifiedKey" @change="changeUnified(($event.target as HTMLSelectElement).value)">
                <option
                  v-if="!providersWithModels.some((p) => p.models.some((m) => `${p.id}::${m.id}` === unifiedKey))"
                  :value="unifiedKey"
                  disabled
                >
                  当前配置不可用（{{ routes.unified.model }}）
                </option>
                <optgroup v-for="p in providersWithModels" :key="p.id" :label="p.name">
                  <option v-for="m in p.models" :key="m.id" :value="`${p.id}::${m.id}`">{{ m.label }}（{{ m.id }}）</option>
                </optgroup>
              </select>
              <select
                v-if="thinkingKindFor(routes.unified) === 'deepseek'"
                class="input sel sel-narrow"
                :value="routes.unified.thinking || ''"
                @change="changeUnifiedThinking(($event.target as HTMLSelectElement).value)"
              >
                <option v-for="r in THINKING_OPTIONS" :key="r.value" :value="r.value">{{ r.label }}</option>
              </select>
              <select
                v-else-if="thinkingKindFor(routes.unified) === 'legacy'"
                class="input sel sel-narrow"
                :value="routes.unified.reasoning || ''"
                @change="changeUnifiedReasoning(($event.target as HTMLSelectElement).value)"
              >
                <option value="">默认思考</option>
                <option v-for="r in REASONING_OPTIONS" :key="r.value" :value="r.value">{{ r.label }}</option>
              </select>
              <span v-else class="rt-na">—</span>
            </div>
          </div>

          <!-- 按任务精细分配 -->
          <div v-else class="route-table">
            <div class="rt-head">
              <span>任务</span>
              <span>模型（服务商 · 模型）</span>
              <span>思考</span>
            </div>
            <div v-for="t in tasks" :key="t.id" class="route-row">
              <div class="rt-task">
                <b>{{ t.label }}</b>
                <span class="rt-desc">{{ t.desc }}</span>
              </div>
              <select class="input sel" :value="keyOf(t.id)" @change="changeRoute(t.id, ($event.target as HTMLSelectElement).value)">
                <option v-if="!isKnownKey(t.id)" :value="keyOf(t.id)" disabled>当前配置不可用（{{ refOf(t.id)?.model }}）</option>
                <optgroup v-for="p in providersWithModels" :key="p.id" :label="p.name">
                  <option v-for="m in p.models" :key="m.id" :value="`${p.id}::${m.id}`">{{ m.label }}（{{ m.id }}）</option>
                </optgroup>
              </select>
              <select
                v-if="thinkingKindFor(refOf(t.id)) === 'deepseek'"
                class="input sel sel-narrow"
                :value="refOf(t.id)?.thinking || ''"
                @change="changeThinking(t.id, ($event.target as HTMLSelectElement).value)"
              >
                <option v-for="r in THINKING_OPTIONS" :key="r.value" :value="r.value">{{ r.label }}</option>
              </select>
              <select
                v-else-if="thinkingKindFor(refOf(t.id)) === 'legacy'"
                class="input sel sel-narrow"
                :value="refOf(t.id)?.reasoning || ''"
                @change="changeReasoning(t.id, ($event.target as HTMLSelectElement).value)"
              >
                <option value="">默认</option>
                <option v-for="r in REASONING_OPTIONS" :key="r.value" :value="r.value">{{ r.label }}</option>
              </select>
              <span v-else class="rt-na">—</span>
            </div>
          </div>
          <p class="route-foot">
            「统一模型」全部任务共用一个模型；「按任务精细分配」可为每个任务单独选模型与思考模式。DeepSeek 的 Flash / Pro 均支持非思考与思考模式（思考·高 / 思考·最高）——思考模式下温度等采样参数不生效（官方接口行为）。
          </p>
        </section>
      </template>
    </main>

    <ProviderModal v-if="showModal" :provider="editing" :templates="templates" @close="showModal = false" @saved="onSaved" />

    <!-- 删除确认 -->
    <div v-if="deleting" class="modal-backdrop" @click.self="deleting = null">
      <div class="modal modal-sm" role="dialog" aria-modal="true" aria-label="删除服务商">
        <span class="eyebrow danger">删除服务商</span>
        <h2 class="modal-title">删除「{{ deleting.name }}」？</h2>
        <p class="modal-sub">保存的 Key 与模型列表会一起删除，且无法恢复。仍被模型路由引用的服务商需要先在路由里换掉。</p>
        <div class="modal-foot">
          <span class="hint"></span>
          <button class="btn btn-ghost" @click="deleting = null">取消</button>
          <button class="btn btn-danger" :disabled="deleteBusy" @click="confirmDelete">{{ deleteBusy ? '删除中…' : '确认删除' }}</button>
        </div>
      </div>
    </div>

    <transition name="fade">
      <div v-if="toast" class="toast" :class="{ bad: toastBad }">{{ toast }}</div>
    </transition>
  </div>
</template>

<style scoped>
.models-page {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
}
.topbar {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 28px;
  border-bottom: 1px solid var(--line);
  background: rgba(251, 248, 242, 0.7);
  backdrop-filter: blur(6px);
  position: sticky;
  top: 0;
  z-index: 10;
}
.brand {
  display: flex;
  align-items: center;
  gap: 9px;
  color: inherit;
  flex: none;
  white-space: nowrap;
}
.brand-name {
  white-space: nowrap;
}
.tb-sep {
  color: var(--line-strong);
}
.tb-title {
  font-size: 12.5px;
  color: var(--ink-2);
  letter-spacing: 0.04em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.topbar .btn {
  flex: none;
}
.spacer {
  flex: 1;
}
.wrap {
  width: min(1040px, 100%);
  margin: 0 auto;
  padding: 30px 24px 72px;
}
.page-head h1 {
  font-size: 27px;
  font-weight: 700;
}
.page-head p {
  margin: 6px 0 0;
  color: var(--ink-2);
  font-size: 13px;
  max-width: 680px;
}
.loading {
  padding: 40px 0;
  color: var(--ink-3);
}
.section {
  margin-top: 30px;
}
.sec-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
}
.sec-title {
  font-size: 18px;
  font-weight: 700;
}
.sec-sub {
  font-size: 12px;
  color: var(--ink-3);
}
.saved-tip {
  font-size: 12px;
  color: var(--ink-3);
}
.saved-tip.ok {
  color: var(--jade);
}
.empty-card {
  background: var(--surface);
  border: 1px dashed var(--line-strong);
  border-radius: 12px;
  padding: 26px;
  text-align: center;
  color: var(--ink-2);
  font-size: 13px;
}

/* 服务商卡片 */
.pv-card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 14px 18px 14px;
  margin-bottom: 12px;
}
.pv-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.pv-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--line-strong);
  flex: none;
}
.pv-dot.filled {
  background: var(--jade);
}
.pv-dot.ok {
  background: var(--jade);
  box-shadow: 0 0 0 3px var(--jade-soft);
}
.pv-dot.bad {
  background: var(--danger);
  box-shadow: 0 0 0 3px var(--danger-soft);
}
.pv-name {
  font-size: 15px;
  font-family: var(--font-serif);
}
.pv-test {
  font-size: 12px;
  color: var(--jade);
}
.pv-test.bad {
  color: var(--danger);
}
.pv-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}
.pv-actions .danger {
  color: var(--danger);
}
.pv-actions .danger:hover {
  color: var(--danger);
  background: var(--danger-soft);
}
.pv-meta {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--ink-2);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.pv-meta .sep {
  color: var(--line-strong);
}
.pv-key.warn {
  color: var(--gold);
  font-weight: 600;
}
.mono {
  font-family: var(--font-mono);
  font-size: 12px;
}
.pv-models {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.model-chip {
  font-family: var(--font-mono);
  font-size: 11.5px;
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--ink-2);
}
.pv-error {
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 12.5px;
  border-left: 3px solid var(--danger);
}

/* 路由表 */
.mode-toggle {
  display: inline-flex;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  background: var(--surface-2);
}
.mode-toggle button {
  border: 0;
  background: transparent;
  padding: 5px 12px;
  font-size: 12.5px;
  color: var(--ink-2);
  cursor: pointer;
}
.mode-toggle button.on {
  background: var(--surface);
  color: var(--accent);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}
.route-table {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
}
.rt-head {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr) 92px;
  gap: 14px;
  padding: 10px 18px;
  background: var(--surface-2);
  font-size: 11.5px;
  color: var(--ink-3);
  letter-spacing: 0.04em;
}
.route-row {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr) 92px;
  gap: 14px;
  align-items: center;
  padding: 10px 18px;
  border-top: 1px solid var(--line);
}
.route-table .rt-head + .route-row {
  border-top: 0;
}
.route-unified {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
}
.route-unified .route-row {
  border-top: 0;
}
.rt-task {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.rt-task b {
  font-size: 13.5px;
  font-weight: 600;
}
.rt-desc {
  font-size: 11.5px;
  color: var(--ink-3);
  line-height: 1.5;
}
.sel {
  width: 100%;
  padding: 7px 10px;
  font-size: 13px;
  min-width: 0;
}
.sel-narrow {
  padding: 7px 6px;
}
.rt-na {
  text-align: center;
  color: var(--ink-3);
}
.route-foot {
  margin: 10px 2px 0;
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.7;
}

.modal-sm {
  width: min(440px, 100%);
}
.eyebrow {
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.08em;
  color: var(--accent);
}
.eyebrow.danger {
  color: var(--danger);
}
.modal-title {
  margin-top: 4px;
  font-size: 21px;
  font-weight: 700;
}
.modal-sub {
  margin: 6px 0 2px;
  font-size: 13px;
  color: var(--ink-2);
  line-height: 1.75;
}
.btn-danger {
  background: var(--danger);
  color: #fff;
  font-weight: 600;
}
.btn-danger:hover:not(:disabled) {
  background: #93291d;
}
.toast {
  position: fixed;
  left: 50%;
  bottom: 28px;
  transform: translateX(-50%);
  background: var(--ink);
  color: #f6efe0;
  padding: 9px 18px;
  border-radius: 999px;
  font-size: 13px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.2);
  z-index: 80;
}
.toast.bad {
  background: var(--danger);
}

@media (max-width: 760px) {
  .topbar {
    padding: 10px 14px;
    gap: 8px;
  }
  .tb-sep {
    display: none;
  }
  .tb-title {
    font-size: 12px;
  }
  .wrap {
    padding: 20px 14px 56px;
  }
  .rt-head {
    display: none;
  }
  .route-row {
    grid-template-columns: minmax(0, 1fr) 84px;
    gap: 8px 10px;
    padding: 12px 14px;
  }
  .rt-task {
    grid-column: 1 / -1;
  }
  .sel-narrow {
    grid-column: 2;
  }
  .rt-na {
    display: none;
  }
  .pv-actions {
    width: 100%;
    margin-top: 4px;
  }
}
</style>
