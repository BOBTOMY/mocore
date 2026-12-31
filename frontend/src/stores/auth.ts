import { defineStore } from 'pinia'
import { api, type User } from '../api'

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as User | null,
    initialized: null as boolean | null,
    ready: false,
    /** 连不上后端（断网 / 服务未启动）：PWA 壳可离线打开，但登录与书稿必须先恢复连接 */
    offline: false,
  }),
  actions: {
    async refresh() {
      try {
        const status = await api<{ initialized: boolean }>('/setup/status')
        this.initialized = status.initialized
        if (status.initialized) {
          try {
            this.user = await api<User>('/auth/me')
          } catch {
            this.user = null
          }
        } else {
          this.user = null
        }
        this.offline = false
      } catch {
        this.offline = true
      } finally {
        this.ready = true
      }
    },
    async login(username: string, password: string) {
      this.user = await api<User>('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
    },
    async setup(payload: { username: string; password: string; books_dir?: string }) {
      this.user = await api<User>('/auth/setup', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      this.initialized = true
    },
    async logout() {
      await api('/auth/logout', { method: 'POST' })
      this.user = null
    },
  },
})
