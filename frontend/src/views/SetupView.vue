<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, type SetupStatus } from '../api'
import { useAuthStore } from '../stores/auth'

const router = useRouter()
const auth = useAuthStore()

const status = ref<SetupStatus | null>(null)
const username = ref('admin')
const password = ref('')
const confirm = ref('')
const booksDir = ref('')
const error = ref('')
const submitting = ref(false)

onMounted(async () => {
  try {
    status.value = await api<SetupStatus>('/setup/status')
    booksDir.value = status.value.books_dir
  } catch (e) {
    error.value = (e as Error).message
  }
})

async function submit() {
  error.value = ''
  if (username.value.trim().length < 2) {
    error.value = '用户名至少 2 个字符'
    return
  }
  if (password.value.length < 8) {
    error.value = '密码至少 8 位'
    return
  }
  if (password.value !== confirm.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  submitting.value = true
  try {
    const payload: { username: string; password: string; books_dir?: string } = {
      username: username.value.trim(),
      password: password.value,
    }
    const dir = booksDir.value.trim()
    if (dir && status.value && dir !== status.value.books_dir) payload.books_dir = dir
    await auth.setup(payload)
    router.replace({ name: 'shelf' })
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="auth-page">
    <section class="auth-card">
      <div class="brand">
        <span class="seal">墨</span>
        <span class="brand-name">墨核<em>MoCore</em></span>
      </div>

      <h1 class="title">初次见面，先把家安好</h1>
      <p class="lead">这是一个只属于你的写作空间：书稿放在你的 NAS / 本地目录里，浏览器即开即写。</p>

      <form @submit.prevent="submit">
        <label class="field-label" for="setup-username">管理员账号</label>
        <input id="setup-username" v-model="username" class="input" autocomplete="username" placeholder="admin" />

        <div class="two-col">
          <div>
            <label class="field-label" for="setup-password">密码（至少 8 位）</label>
            <input
              id="setup-password"
              v-model="password"
              class="input"
              type="password"
              autocomplete="new-password"
              placeholder="设置登录密码"
            />
          </div>
          <div>
            <label class="field-label" for="setup-confirm">再输一次</label>
            <input
              id="setup-confirm"
              v-model="confirm"
              class="input"
              type="password"
              autocomplete="new-password"
              placeholder="确认密码"
            />
          </div>
        </div>

        <label class="field-label" for="setup-books">
          书稿目录 <span class="opt">默认 /data/novels，可改成 NAS 上的其它挂载路径</span>
        </label>
        <input id="setup-books" v-model="booksDir" class="input mono" placeholder="/data/novels" spellcheck="false" />
        <p class="field-hint">需填绝对路径，且当前进程可写。之后在「存储与同步」里也能改。</p>

        <div v-if="error" class="error-text">{{ error }}</div>

        <button class="btn btn-primary btn-block" type="submit" :disabled="submitting">
          {{ submitting ? '正在初始化…' : '完成初始化，进入书架 →' }}
        </button>
      </form>

      <p class="foot-note">
        初始化时会自动预置 <b>DeepSeek</b> 模型模板与默认路由（Key 由你之后在设置里填），也可以换成任意 OpenAI 兼容服务或本地 Ollama。
      </p>
    </section>
  </main>
</template>

<style scoped>
.auth-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 28px 16px;
}
.auth-card {
  width: min(560px, 100%);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: 30px 32px 26px;
  box-shadow: var(--shadow);
}
.title {
  margin-top: 22px;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.3;
}
.lead {
  margin: 8px 0 4px;
  color: var(--ink-2);
  font-size: 13.5px;
  line-height: 1.7;
}
.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.mono {
  font-family: var(--font-mono);
  font-size: 13px;
}
.btn-block {
  width: 100%;
  height: 42px;
  margin-top: 22px;
  font-size: 14px;
}
.foot-note {
  margin: 16px 0 0;
  font-size: 12px;
  color: var(--ink-3);
  line-height: 1.7;
}
@media (max-width: 520px) {
  .auth-card {
    padding: 24px 20px 20px;
  }
  .two-col {
    grid-template-columns: 1fr;
    gap: 0;
  }
}
</style>
