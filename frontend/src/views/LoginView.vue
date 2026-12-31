<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'

const router = useRouter()
const auth = useAuthStore()

const username = ref('')
const password = ref('')
const error = ref('')
const submitting = ref(false)
const retrying = ref(false)

async function retry() {
  if (retrying.value) return
  retrying.value = true
  try {
    await auth.refresh()
    if (!auth.offline) {
      if (auth.user) router.replace({ name: 'shelf' })
      else if (!auth.initialized) router.replace({ name: 'setup' })
    }
  } finally {
    retrying.value = false
  }
}

async function submit() {
  error.value = ''
  if (!username.value.trim() || !password.value) {
    error.value = '请输入用户名和密码'
    return
  }
  submitting.value = true
  try {
    await auth.login(username.value.trim(), password.value)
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

      <h1 class="title">欢迎回来</h1>
      <p class="lead">登录后继续写你的故事。</p>

      <div v-if="auth.offline" class="offline-box">
        <p>当前处于离线状态：页面壳已缓存，但登录与书稿数据需要连上墨核服务后再操作。</p>
        <button class="btn btn-ghost btn-sm" type="button" :disabled="retrying" @click="retry">
          {{ retrying ? '连接中…' : '重试连接' }}
        </button>
      </div>

      <form @submit.prevent="submit">
        <label class="field-label" for="login-username">用户名</label>
        <input
          id="login-username"
          v-model="username"
          class="input"
          autocomplete="username"
          placeholder="admin"
          autofocus
        />

        <label class="field-label" for="login-password">密码</label>
        <input
          id="login-password"
          v-model="password"
          class="input"
          type="password"
          autocomplete="current-password"
          placeholder="登录密码"
        />

        <div v-if="error" class="error-text">{{ error }}</div>

        <button class="btn btn-primary btn-block" type="submit" :disabled="submitting">
          {{ submitting ? '登录中…' : '登录 →' }}
        </button>
      </form>

      <p class="foot-note">书稿只存在你自己的目录里。登录状态保持 30 天。</p>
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
  width: min(420px, 100%);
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
}
.lead {
  margin: 6px 0 4px;
  color: var(--ink-2);
  font-size: 13.5px;
}
.btn-block {
  width: 100%;
  height: 42px;
  margin-top: 22px;
  font-size: 14px;
}
.offline-box {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--gold-soft);
  border-left: 3px solid var(--gold);
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--ink-2);
}
.offline-box p {
  margin: 0 0 8px;
}
.foot-note {
  margin: 16px 0 0;
  font-size: 12px;
  color: var(--ink-3);
}
</style>
